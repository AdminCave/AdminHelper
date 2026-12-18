### Changed

- **Install:** If a value for `CA_ROOT_PASSPHRASE` is left in `.env`, the summary at the end of `install.sh` names
  the next steps: store the passphrase separately, clear the value and run `docker compose up -d` (R-2014).
