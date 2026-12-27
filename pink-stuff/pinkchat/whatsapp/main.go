// pinK.chat WhatsApp test client.
// Pairing is QR only, no API keys. Session lives in /data/session.db.
// After pairing it sends one test message to the own number and then
// listens, appending incoming text messages to /data/messages.log.
package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	_ "github.com/mattn/go-sqlite3"
	"github.com/mdp/qrterminal/v3"
	"go.mau.fi/whatsmeow"
	waE2E "go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/store"
	"go.mau.fi/whatsmeow/store/sqlstore"
	"go.mau.fi/whatsmeow/types/events"
	waLog "go.mau.fi/whatsmeow/util/log"
	"google.golang.org/protobuf/proto"
)

var dataDir = "/data"

func logMessage(line string) {
	path := filepath.Join(dataDir, "messages.log")
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
	if err != nil {
		return
	}
	defer f.Close()
	fmt.Fprintln(f, line)
}

func main() {
	checkOnly := flag.Bool("check", false, "len overit prihlasenie a skoncit")
	noTest := flag.Bool("no-test", false, "neposielat testovaciu spravu sebe")
	sendText := flag.String("send", "", "poslat tento text do chatu so sebou a skoncit")
	flag.Parse()
	syscall.Umask(0077)
	if d := os.Getenv("PINKCHAT_WHATSAPP_DATA"); d != "" {
		dataDir = d
	}
	if err := os.MkdirAll(dataDir, 0700); err != nil {
		fmt.Println("chyba:", err)
		os.Exit(1)
	}

	ctx := context.Background()
	dbLog := waLog.Stdout("DB", "ERROR", true)
	dsn := "file:" + filepath.Join(dataDir, "session.db") + "?_foreign_keys=on"
	container, err := sqlstore.New(ctx, "sqlite3", dsn, dbLog)
	if err != nil {
		fmt.Println("chyba databazy:", err)
		os.Exit(1)
	}
	deviceStore, err := container.GetFirstDevice(ctx)
	if err != nil {
		fmt.Println("chyba zariadenia:", err)
		os.Exit(1)
	}
	// Name shown in WhatsApp linked devices.
	store.DeviceProps.Os = proto.String("pinK.chat")

	clientLog := waLog.Stdout("WA", "ERROR", true)
	client := whatsmeow.NewClient(deviceStore, clientLog)

	connected := make(chan struct{}, 1)
	client.AddEventHandler(func(evt any) {
		switch v := evt.(type) {
		case *events.Connected:
			select {
			case connected <- struct{}{}:
			default:
			}
		case *events.PairSuccess:
			fmt.Println("Prepojenie preslo.")
		case *events.LoggedOut:
			fmt.Println("Odhlasene zo strany WhatsAppu, QR treba naskenovat znova.")
		case *events.Message:
			text := v.Message.GetConversation()
			if text == "" && v.Message.GetExtendedTextMessage() != nil {
				text = v.Message.GetExtendedTextMessage().GetText()
			}
			if text == "" {
				return
			}
			line := fmt.Sprintf("%s od=%s chat=%s vlastna=%v text=%s",
				time.Now().Format(time.RFC3339), v.Info.Sender.String(),
				v.Info.Chat.String(), v.Info.IsFromMe, strings.ReplaceAll(text, "\n", " "))
			logMessage(line)
			fmt.Println("Sprava:", text)
		}
	})

	if client.Store.ID == nil {
		fmt.Println("Naskenuj QR kod v mobile: WhatsApp, Nastavenia,")
		fmt.Println("Prepojene zariadenia, Prepojit zariadenie.")
		fmt.Println("QR sa obnovuje, naskenuj ten, co prave svieti.")
		qrChan, err := client.GetQRChannel(ctx)
		if err != nil {
			fmt.Println("chyba QR kanala:", err)
			os.Exit(1)
		}
		if err := client.Connect(); err != nil {
			fmt.Println("chyba pripojenia:", err)
			os.Exit(1)
		}
		for evt := range qrChan {
			if evt.Event == "code" {
				fmt.Println()
				qrterminal.GenerateHalfBlock(evt.Code, qrterminal.L, os.Stdout)
			} else {
				fmt.Println("QR udalost:", evt.Event)
				if evt.Event == "success" {
					break
				}
				if evt.Event == "timeout" || evt.Event == "error" {
					fmt.Println("QR vyprsalo, spusti prikaz znova.")
					os.Exit(1)
				}
			}
		}
	} else {
		if err := client.Connect(); err != nil {
			fmt.Println("chyba pripojenia:", err)
			os.Exit(1)
		}
	}

	select {
	case <-connected:
	case <-time.After(60 * time.Second):
		fmt.Println("Pripojenie sa nedockalo, skus znova.")
		os.Exit(1)
	}
	// Give the socket a moment to finish the login handshake.
	time.Sleep(2 * time.Second)
	if client.Store.ID == nil {
		fmt.Println("Stale neprihlasene.")
		os.Exit(1)
	}
	fmt.Println("Prihlasene ako prepojene zariadenie pinK.chat.")

	if *sendText != "" {
		own := client.Store.ID.ToNonAD()
		msg := &waE2E.Message{Conversation: proto.String(*sendText)}
		if _, err := client.SendMessage(ctx, own, msg); err != nil {
			fmt.Println("odoslanie zlyhalo:", err)
			client.Disconnect()
			os.Exit(1)
		}
		fmt.Println("Sprava odisla do chatu so sebou.")
		client.Disconnect()
		return
	}

	if !*noTest {
		own := client.Store.ID.ToNonAD()
		msg := &waE2E.Message{Conversation: proto.String(
			"Ahoj Matus, tu pinK.chat test cez WhatsApp. Ak tuto spravu vidis, chat funguje. Snowie")}
		if _, err := client.SendMessage(ctx, own, msg); err != nil {
			fmt.Println("testovacia sprava zlyhala:", err)
		} else {
			fmt.Println("Testovacia sprava odisla do chatu so sebou.")
		}
	}

	if *checkOnly {
		client.Disconnect()
		return
	}
	fmt.Println("Pocuvam spravy, koniec cez Ctrl+C.")
	c := make(chan os.Signal, 1)
	signal.Notify(c, os.Interrupt, syscall.SIGTERM)
	<-c
	client.Disconnect()
}
