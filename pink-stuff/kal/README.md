# K.al, calendar for pinK.vin

Version 0.5.0, part of pinK.stuff, the optional packages of pinK.vin.
Pure text calendar in an 80x25 screen, no GUI, no mouse.
Python 3 standard library only.

## What it does

- Month view with event dots, agenda for the coming days, search
  with slash, event detail with place, recurrence, reminder and note.
- iCal reading from a public link or a file, read only, no account.
- Local calendar in ~/.local/share/kal/local.ics, add with n or
  --add, backed up with the rest of the configuration.
- CalDAV read and write: calendar-query REPORT, PUT for new and
  edited events, DELETE from the detail view. Basic or Digest auth,
  password from an environment variable or getpass, never stored in
  sources.txt.
- Offline cache in ~/.cache/kal. Without network the agenda works
  from cache and says how old the cache is.
- Reminders and invitations, RSVP answers.

## Usage

    kal                   interactive calendar
    kal --agenda          print the agenda and exit
    kal --sync            sync sources and exit
    kal --offline         cache only, no network
    kal --add "Dentist" --when "2027-01-15 09:00"
    kal --discover you@example.com --save-sources
    kal --version

Sources live in ~/.config/kal/sources.txt, see sources.example.
Honest limits: first public versions, expect bugs, keep a backup of
your calendar data.
