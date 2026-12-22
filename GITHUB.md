# GitHub setup, waiting for approval

Nothing has been pushed. Proposed repository:

- Owner and name: matusfm/pinkvin
- Visibility: public
- Description: Pure CLI Linux with no GUI, a finished text desktop for
  old computers and small virtual machines. Based on Alpine Linux.
- Homepage: https://kacmar.online/pinkvin
- Topics: linux, alpine-linux, cli, tui, old-computers, retrocomputing,
  text-mode, lightweight, i686, terminal
- Social preview: assets/logo-a.png

Push commands after approval, from this directory:

    git init -b main
    git add .
    git commit -m "pinK.vin 0.1 prototype, English GitHub repository"
    gh repo create matusfm/pinkvin --public --source . --remote origin --push
    gh repo edit matusfm/pinkvin --description "Pure CLI Linux with no GUI, a finished text desktop for old computers and small virtual machines. Based on Alpine Linux." --homepage https://kacmar.online/pinkvin --add-topic linux --add-topic alpine-linux --add-topic cli --add-topic tui --add-topic old-computers --add-topic retrocomputing --add-topic text-mode --add-topic lightweight --add-topic i686 --add-topic terminal

This staging repository contains documentation, logos and the prototype
screenshot only. Scripts, configuration and VM units stay in the local
prototype repository until the i686 image and first-boot wizard settle,
so nothing half-finished or machine-specific is published.
