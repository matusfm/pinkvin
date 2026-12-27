// pinK.chat WebRTC pomocník, len zvuk.
//
// JSON riadky na stdin a stdout. Signalizáciu robí pinkchat.py,
// tento proces robí ICE, DTLS, SRTP a Opus cez Pion a mikrofón
// s reproduktorom cez arecord a aplay z alsa-utils. Bez zvukového
// zariadenia skončí chybou, ticho ani falošný hovor nevyrába.
// Testovací režim bez zariadení sa zapína výslovne cez test_audio
// v príkaze alebo PINKCHAT_WEBRTC_TEST_AUDIO=1.
package main

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/pion/webrtc/v4"
	"github.com/pion/webrtc/v4/pkg/media"
	"gopkg.in/hraban/opus.v2"
)

const (
	sampleRate = 48000
	channels   = 2
	frameMs    = 20
	frameSamples = sampleRate * frameMs / 1000
)

type iceServerIn struct {
	URLs       json.RawMessage `json:"urls"`
	URIs       json.RawMessage `json:"uris"`
	Username   string          `json:"username"`
	Credential string          `json:"credential"`
	Password   string          `json:"password"`
}

type command struct {
	Op           string          `json:"op"`
	SDP          string          `json:"sdp"`
	Candidate    string          `json:"candidate"`
	MLine        *uint16         `json:"mline"`
	SDPMid       string          `json:"sdp_mid"`
	ICEServers   json.RawMessage `json:"ice_servers"`
	AudioIn      string          `json:"audio_in"`
	AudioOut     string          `json:"audio_out"`
	TestAudio    bool            `json:"test_audio"`
	DataChannels bool            `json:"data_channels"`
	Muted        bool            `json:"muted"`
	Volume       *int            `json:"volume"`
}

type helper struct {
	mu        sync.Mutex
	outMu     sync.Mutex
	pc        *webrtc.PeerConnection
	track     *webrtc.TrackLocalStaticSample
	encoder   *opus.Encoder
	decoder   *opus.Decoder
	capture   *exec.Cmd
	playback  *exec.Cmd
	playIn    io.WriteCloser
	muted     atomic.Bool
	volume    atomic.Int32
	remoteSet bool
	earlyICE  []webrtc.ICECandidateInit
	iceDC     *webrtc.DataChannel
	muteDC    *webrtc.DataChannel
	done      chan struct{}
	doneOnce  sync.Once
}

func (h *helper) emit(event string, values map[string]any) {
	data := map[string]any{"event": event}
	for k, v := range values {
		data[k] = v
	}
	raw, _ := json.Marshal(data)
	h.outMu.Lock()
	defer h.outMu.Unlock()
	os.Stdout.Write(append(raw, '\n'))
}

func (h *helper) fail(format string, args ...any) {
	h.emit("error", map[string]any{"error": fmt.Sprintf(format, args...)})
}

func parseICEServers(raw json.RawMessage) []webrtc.ICEServer {
	if len(raw) == 0 {
		return nil
	}
	var servers []iceServerIn
	if err := json.Unmarshal(raw, &servers); err != nil {
		// Delta Chat ice_servers vracia JSON text, nie pole.
		var text string
		if err2 := json.Unmarshal(raw, &text); err2 == nil {
			_ = json.Unmarshal([]byte(text), &servers)
		}
	}
	out := []webrtc.ICEServer{}
	for _, server := range servers {
		urls := []string{}
		for _, field := range []json.RawMessage{server.URLs, server.URIs} {
			if len(field) == 0 {
				continue
			}
			var many []string
			if err := json.Unmarshal(field, &many); err == nil {
				urls = append(urls, many...)
				continue
			}
			var one string
			if err := json.Unmarshal(field, &one); err == nil && one != "" {
				urls = append(urls, one)
			}
		}
		if len(urls) == 0 {
			continue
		}
		credential := server.Credential
		if credential == "" {
			credential = server.Password
		}
		out = append(out, webrtc.ICEServer{
			URLs:       urls,
			Username:   server.Username,
			Credential: credential,
		})
	}
	return out
}

func validDevice(device string) bool {
	if device == "" || device == "default" {
		return true
	}
	for _, r := range device {
		if !(r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' ||
			r >= '0' && r <= '9' || strings.ContainsRune("_:.=-", r)) {
			return false
		}
	}
	return true
}

func (h *helper) startAudio(cmd command) error {
	testAudio := cmd.TestAudio ||
		os.Getenv("PINKCHAT_WEBRTC_TEST_AUDIO") == "1"
	if testAudio {
		h.emit("started", map[string]any{"test_audio": true})
		go h.captureLoop(nil)
		return nil
	}
	audioIn := cmd.AudioIn
	if audioIn == "" {
		audioIn = os.Getenv("PINKCHAT_AUDIO_IN")
	}
	audioOut := cmd.AudioOut
	if audioOut == "" {
		audioOut = os.Getenv("PINKCHAT_AUDIO_OUT")
	}
	if !validDevice(audioIn) || !validDevice(audioOut) {
		return fmt.Errorf("neplatný názov ALSA zariadenia")
	}
	recordArgs := []string{"-q", "-t", "raw", "-f", "S16_LE",
		"-r", "48000", "-c", "2"}
	if audioIn != "" && audioIn != "default" {
		recordArgs = append(recordArgs, "-D", audioIn)
	}
	playArgs := []string{"-q", "-t", "raw", "-f", "S16_LE",
		"-r", "48000", "-c", "2"}
	if audioOut != "" && audioOut != "default" {
		playArgs = append(playArgs, "-D", audioOut)
	}
	h.capture = exec.Command("arecord", recordArgs...)
	h.capture.Stderr = os.Stderr
	captureOut, err := h.capture.StdoutPipe()
	if err != nil {
		return err
	}
	if err := h.capture.Start(); err != nil {
		return fmt.Errorf("arecord sa nespustil, chýba alsa-utils alebo mikrofón: %w", err)
	}
	h.playback = exec.Command("aplay", playArgs...)
	h.playback.Stderr = os.Stderr
	h.playIn, err = h.playback.StdinPipe()
	if err != nil {
		return err
	}
	if err := h.playback.Start(); err != nil {
		return fmt.Errorf("aplay sa nespustil, chýba alsa-utils alebo reproduktor: %w", err)
	}
	h.emit("started", map[string]any{"test_audio": false})
	go h.captureLoop(captureOut)
	return nil
}

func (h *helper) captureLoop(reader io.Reader) {
	pcmBytes := make([]byte, frameSamples*channels*2)
	pcm := make([]int16, frameSamples*channels)
	packet := make([]byte, 1500)
	ticker := time.NewTicker(frameMs * time.Millisecond)
	defer ticker.Stop()
	for {
		select {
		case <-h.done:
			return
		case <-ticker.C:
		}
		if reader != nil {
			if _, err := io.ReadFull(reader, pcmBytes); err != nil {
				select {
				case <-h.done:
				default:
					h.fail("Mikrofón prestal dávať zvuk: %v", err)
				}
				return
			}
			for i := range pcm {
				pcm[i] = int16(binary.LittleEndian.Uint16(pcmBytes[i*2:]))
			}
		} else {
			for i := range pcm {
				pcm[i] = 0
			}
		}
		if h.muted.Load() {
			for i := range pcm {
				pcm[i] = 0
			}
		}
		n, err := h.encoder.Encode(pcm, packet)
		if err != nil {
			h.fail("Opus kódovanie zlyhalo: %v", err)
			return
		}
		if h.track != nil {
			_ = h.track.WriteSample(media.Sample{
				Data:     append([]byte(nil), packet[:n]...),
				Duration: frameMs * time.Millisecond,
			})
		}
	}
}

func (h *helper) playPCM(pcm []int16) {
	if h.playIn == nil {
		return
	}
	volume := h.volume.Load()
	buf := make([]byte, len(pcm)*2)
	for i, sample := range pcm {
		scaled := int32(sample) * volume / 100
		if scaled > 32767 {
			scaled = 32767
		}
		if scaled < -32768 {
			scaled = -32768
		}
		binary.LittleEndian.PutUint16(buf[i*2:], uint16(int16(scaled)))
	}
	_, _ = h.playIn.Write(buf)
}

func (h *helper) onTrack(track *webrtc.TrackRemote, _ *webrtc.RTPReceiver) {
	if track.Kind() != webrtc.RTPCodecTypeAudio {
		h.emit("state", map[string]any{"state": "video-odmietnuté"})
		return
	}
	h.emit("state", map[string]any{"state": "audio-track"})
	pcm := make([]int16, frameSamples*channels*3)
	var lastSeq uint16
	first := true
	for {
		packet, _, err := track.ReadRTP()
		if err != nil {
			return
		}
		if !first {
			gap := int(packet.SequenceNumber - lastSeq - 1)
			if gap > 0 && gap <= 5 {
				for i := 0; i < gap; i++ {
					if err := h.decoder.DecodePLC(
						pcm[:frameSamples*channels]); err == nil {
						h.playPCM(pcm[:frameSamples*channels])
					}
				}
			}
		}
		first = false
		lastSeq = packet.SequenceNumber
		n, err := h.decoder.Decode(packet.Payload, pcm)
		if err != nil {
			continue
		}
		h.playPCM(pcm[:n*channels])
	}
}

func (h *helper) setup(cmd command) error {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.pc != nil {
		return fmt.Errorf("WebRTC pomocník už má aktívny hovor")
	}
	var err error
	h.encoder, err = opus.NewEncoder(sampleRate, channels, opus.AppVoIP)
	if err != nil {
		return err
	}
	_ = h.encoder.SetBitrate(32000)
	_ = h.encoder.SetInBandFEC(true)
	_ = h.encoder.SetPacketLossPerc(10)
	h.decoder, err = opus.NewDecoder(sampleRate, channels)
	if err != nil {
		return err
	}
	mediaEngine := &webrtc.MediaEngine{}
	codec := webrtc.RTPCodecParameters{
		RTPCodecCapability: webrtc.RTPCodecCapability{
			MimeType:     webrtc.MimeTypeOpus,
			ClockRate:    sampleRate,
			Channels:     channels,
			SDPFmtpLine:  "minptime=10;useinbandfec=1",
			RTCPFeedback: []webrtc.RTCPFeedback{{Type: "nack"}},
		},
		PayloadType: 111,
	}
	if err := mediaEngine.RegisterCodec(codec, webrtc.RTPCodecTypeAudio); err != nil {
		return err
	}
	api := webrtc.NewAPI(webrtc.WithMediaEngine(mediaEngine))
	h.pc, err = api.NewPeerConnection(webrtc.Configuration{
		ICEServers:   parseICEServers(cmd.ICEServers),
		BundlePolicy: webrtc.BundlePolicyMaxBundle,
	})
	if err != nil {
		return err
	}
	h.track, err = webrtc.NewTrackLocalStaticSample(
		codec.RTPCodecCapability, "audio", "pinkchat")
	if err != nil {
		return err
	}
	if _, err := h.pc.AddTrack(h.track); err != nil {
		return err
	}
	if cmd.DataChannels {
		iceID := uint16(1)
		muteID := uint16(3)
		negotiated := true
		h.iceDC, err = h.pc.CreateDataChannel("iceTrickling",
			&webrtc.DataChannelInit{Negotiated: &negotiated, ID: &iceID})
		if err != nil {
			return err
		}
		h.muteDC, err = h.pc.CreateDataChannel("mutedState",
			&webrtc.DataChannelInit{Negotiated: &negotiated, ID: &muteID})
		if err != nil {
			return err
		}
		h.iceDC.OnMessage(func(msg webrtc.DataChannelMessage) {
			var candidate webrtc.ICECandidateInit
			if err := json.Unmarshal(msg.Data, &candidate); err == nil &&
				candidate.Candidate != "" {
				h.addICE(candidate)
			}
		})
		h.muteDC.OnMessage(func(msg webrtc.DataChannelMessage) {
			var state struct {
				AudioEnabled bool `json:"audioEnabled"`
				VideoEnabled bool `json:"videoEnabled"`
			}
			if err := json.Unmarshal(msg.Data, &state); err == nil {
				h.emit("peer_muted", map[string]any{
					"muted": !state.AudioEnabled})
			}
		})
	}
	h.pc.OnICECandidate(func(candidate *webrtc.ICECandidate) {
		if candidate == nil {
			h.emit("ice", map[string]any{"candidate": "", "mline": 0})
			return
		}
		init := candidate.ToJSON()
		mline := 0
		if init.SDPMLineIndex != nil {
			mline = int(*init.SDPMLineIndex)
		}
		h.emit("ice", map[string]any{
			"candidate": init.Candidate,
			"mline":     mline,
			"sdp_mid":   init.SDPMid,
		})
		if h.iceDC != nil && h.iceDC.ReadyState() == webrtc.DataChannelStateOpen {
			raw, _ := json.Marshal(init)
			_ = h.iceDC.SendText(string(raw))
		}
	})
	h.pc.OnConnectionStateChange(func(state webrtc.PeerConnectionState) {
		h.emit("state", map[string]any{"state": state.String()})
		if state == webrtc.PeerConnectionStateFailed ||
			state == webrtc.PeerConnectionStateClosed {
			h.emit("ended", map[string]any{"reason": state.String()})
		}
	})
	h.pc.OnICEConnectionStateChange(func(state webrtc.ICEConnectionState) {
		h.emit("ice_state", map[string]any{"state": state.String()})
	})
	h.pc.OnTrack(h.onTrack)
	return h.startAudio(cmd)
}

func (h *helper) waitGathering() {
	done := webrtc.GatheringCompletePromise(h.pc)
	select {
	case <-done:
	case <-time.After(8 * time.Second):
	}
}

func (h *helper) offer(cmd command) {
	if err := h.setup(cmd); err != nil {
		h.fail("WebRTC hovor sa nespustil: %v", err)
		return
	}
	offer, err := h.pc.CreateOffer(nil)
	if err != nil {
		h.fail("WebRTC offer sa nevytvoril: %v", err)
		return
	}
	if err := h.pc.SetLocalDescription(offer); err != nil {
		h.fail("WebRTC offer sa nenastavil: %v", err)
		return
	}
	h.waitGathering()
	local := h.pc.LocalDescription()
	h.emit("offer", map[string]any{"sdp": local.SDP})
}

func (h *helper) answer(cmd command) {
	if !strings.Contains(cmd.SDP, "m=audio") {
		h.fail("Druhá strana neposlala audio SDP.")
		return
	}
	if err := h.setup(cmd); err != nil {
		h.fail("WebRTC hovor sa nespustil: %v", err)
		return
	}
	if err := h.pc.SetRemoteDescription(webrtc.SessionDescription{
		Type: webrtc.SDPTypeOffer, SDP: cmd.SDP}); err != nil {
		h.fail("SDP druhej strany sa neprijalo: %v", err)
		return
	}
	h.mu.Lock()
	h.remoteSet = true
	early := h.earlyICE
	h.earlyICE = nil
	h.mu.Unlock()
	for _, candidate := range early {
		_ = h.pc.AddICECandidate(candidate)
	}
	answer, err := h.pc.CreateAnswer(nil)
	if err != nil {
		h.fail("WebRTC answer sa nevytvoril: %v", err)
		return
	}
	if err := h.pc.SetLocalDescription(answer); err != nil {
		h.fail("WebRTC answer sa nenastavil: %v", err)
		return
	}
	h.waitGathering()
	local := h.pc.LocalDescription()
	h.emit("answer", map[string]any{"sdp": local.SDP})
}

func (h *helper) remoteAnswer(cmd command) {
	if h.pc == nil {
		h.fail("WebRTC hovor ešte nebeží.")
		return
	}
	if err := h.pc.SetRemoteDescription(webrtc.SessionDescription{
		Type: webrtc.SDPTypeAnswer, SDP: cmd.SDP}); err != nil {
		h.fail("Answer druhej strany sa neprijal: %v", err)
		return
	}
	h.mu.Lock()
	h.remoteSet = true
	early := h.earlyICE
	h.earlyICE = nil
	h.mu.Unlock()
	for _, candidate := range early {
		_ = h.pc.AddICECandidate(candidate)
	}
	h.emit("remote_set", nil)
}

func (h *helper) addICE(candidate webrtc.ICECandidateInit) {
	h.mu.Lock()
	ready := h.pc != nil && h.remoteSet
	if !ready {
		h.earlyICE = append(h.earlyICE, candidate)
	}
	h.mu.Unlock()
	if ready {
		_ = h.pc.AddICECandidate(candidate)
	}
}

func (h *helper) stop() {
	h.doneOnce.Do(func() { close(h.done) })
	if h.pc != nil {
		_ = h.pc.Close()
	}
	if h.capture != nil && h.capture.Process != nil {
		_ = h.capture.Process.Kill()
	}
	if h.playIn != nil {
		_ = h.playIn.Close()
	}
	if h.playback != nil && h.playback.Process != nil {
		_ = h.playback.Process.Kill()
	}
	h.emit("ended", map[string]any{"reason": "hangup"})
}

func main() {
	h := &helper{done: make(chan struct{})}
	h.volume.Store(70)
	h.emit("ready", nil)
	scanner := bufio.NewScanner(os.Stdin)
	scanner.Buffer(make([]byte, 1024*1024), 4*1024*1024)
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" {
			continue
		}
		var cmd command
		if err := json.Unmarshal([]byte(line), &cmd); err != nil {
			h.fail("WebRTC príkaz sa neprečítal: %v", err)
			continue
		}
		switch cmd.Op {
		case "offer":
			go h.offer(cmd)
		case "answer":
			go h.answer(cmd)
		case "remote_answer":
			h.remoteAnswer(cmd)
		case "ice":
			if cmd.Candidate != "" {
				mline := uint16(0)
				if cmd.MLine != nil {
					mline = *cmd.MLine
				}
				candidate := webrtc.ICECandidateInit{
					Candidate:     cmd.Candidate,
					SDPMLineIndex: &mline,
				}
				if cmd.SDPMid != "" {
					candidate.SDPMid = &cmd.SDPMid
				}
				h.addICE(candidate)
			}
		case "mute":
			h.muted.Store(cmd.Muted)
			if h.muteDC != nil &&
				h.muteDC.ReadyState() == webrtc.DataChannelStateOpen {
				raw, _ := json.Marshal(map[string]bool{
					"audioEnabled": !cmd.Muted,
					"videoEnabled": false,
				})
				_ = h.muteDC.SendText(string(raw))
			}
			h.emit("muted", map[string]any{"muted": cmd.Muted})
		case "volume":
			if cmd.Volume != nil {
				volume := *cmd.Volume
				if volume < 0 {
					volume = 0
				}
				if volume > 100 {
					volume = 100
				}
				h.volume.Store(int32(volume))
				h.emit("volume", map[string]any{"volume": volume})
			}
		case "hangup":
			h.stop()
			return
		default:
			h.fail("Neznámy WebRTC príkaz %s.", cmd.Op)
		}
	}
	h.stop()
}
