### Fixed

- **Monitoring: web_domain hinter einem TLS-Proxy:** Liefert der Webserver ein anderes Zertifikat aus als die Domain von aussen (etwa HAProxy davor), meldet der Agent-Check `certificate` das Backend-Zertifikat nur noch als info, und der zentrale Check `outside` bewertet den Ablauf des oeffentlichen Zertifikats (unter 14 Tagen warning, unter 3 Tagen critical). Erkannt am SHA-256-Abdruck beider Seiten; der Agent meldet ihn ab dieser Version.
