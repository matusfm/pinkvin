# PNKX/1, the pinK.chat protocol

PNKX is the own protocol of pinK.chat, the communicator in
pinK.stuff. The other protocols pinK.chat speaks belong to other
platforms: Jami, Signal, Matrix, WhatsApp, XMPP, Mastodon, Bluesky,
SimpleX, Delta Chat, Briar. PNKX is the tenth road, our own. Pick
only this one and you still have a contact for the maker,
matus@pnkx.kacmar.online. It is not a Signal replacement and does
not pretend to be one. It is a small readable protocol that one
person can implement in an evening.

## Design in one sentence

One line of JSON per frame over TCP with TLS, port 7769. The server
is a relay: it holds accounts, presence and an offline message
queue. Chat goes through the server, call audio never does: PNKX
carries only the invitation and WebRTC signalling, audio goes peer
to peer over SRTP Opus.

## Identity and registration

An address looks like name@pnkx.kacmar.online. Registration is open
directly in the CLI with a proof-of-work challenge against spam,
no email and no phone number. The client keeps a token locally;
whoever holds the token holds the account, so back it up.

## Security, honestly

PNKX chat has no end-to-end encryption yet. The server sees the
messages, like classic email or IRC. TLS protects the wire between
client and server, not the content from the server. Do not send
secrets over PNKX. End-to-end encryption is future work, stated
plainly instead of promised.

## Implementation

pnkx.py in this directory is both client and server, Python 3
standard library only. pnkx_web.py is a small web frontend for the
same relay.

    pnkx register name    register an account on the relay
    pnkx send to text     send a message
    pnkx listen           listen for messages
    pnkx who              who is online
    pnkx server           run your own relay
