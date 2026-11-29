### Changed

- **Webhook dialog: hint on the internal CA:** The dialog that shows a hook's token now tells you that the trigger
  port is signed by the server's internal CA, so the curl example needs `--cacert` rather than `-k`. The operations
  page in the admin guide is corrected, and a few internal tests and comments are tidied.
