// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/* Web UI translations. Originally seeded from the old server frontend, then pruned
 * to the keys the web client actually uses (audit 2.53) — add only keys with a real
 * caller; the i18n.test.ts "no unused keys" guard fails on dead ones. */

export type Language = 'de' | 'en';
export type Translations = Record<Language, Record<string, string>>;

export const translations: Translations = {
  de: {
    'error.generic': 'Fehler',
    'error.timeout': 'Zeitüberschreitung: Der Server hat nicht rechtzeitig geantwortet.',
    'error.unreachable': 'Der Server ist gerade nicht erreichbar. Die Anmeldung bleibt bestehen.',
    // ── Login ──────────────────────────────────────────────────────────
    'login.username': 'Benutzername',
    'login.password': 'Passwort',
    'login.submit': 'Anmelden',
    'login.failed': 'Anmeldung fehlgeschlagen',
    'toast.session.idle': 'Nach {minutes} Minuten ohne Bedienung abgemeldet.',
    'toast.kind.success': 'Erfolg',
    'toast.kind.error': 'Fehler',
    'toast.kind.info': 'Hinweis',
    'toast.logout.unconfirmed':
      'Der Server hat die Abmeldung nicht bestätigt. Sie wird beim nächsten Laden der Seite nachgeholt.',

    // ── Nav ────────────────────────────────────────────────────────────
    'nav.users': 'Benutzer',
    'nav.apikeys': 'API-Keys',
    'nav.hooks': 'Hooks',
    'nav.frp': 'FRP Tunnels',
    'nav.notifications': 'Benachrichtigungen',
    'nav.certificates': 'Zertifikate',
    'nav.audit': 'Audit-Log',
    'nav.logout': 'Abmelden',
    'theme.toggle': 'Design umschalten',

    // ── Roles ──────────────────────────────────────────────────────────
    'role.admin': 'Admin',
    'role.user': 'Benutzer',

    // ── Common Actions ─────────────────────────────────────────────────
    'action.save': 'Speichern',
    'action.cancel': 'Abbrechen',
    'action.confirm': 'Bestätigen',
    'confirm.title': 'Bestätigung',
    'action.delete': 'Löschen',
    'action.edit': 'Bearbeiten',
    'action.close': 'Schließen',
    'modal.guard.form': 'Dialog schließen? Die Eingaben gehen verloren.',
    'modal.guard.confirm': 'Trotzdem schließen',
    'modal.guard.secret': 'Dialog schließen? Der Schlüssel wird danach nicht mehr angezeigt.',
    'ui.search': 'Suchen',
    'ui.clear': 'Leeren',
    'ui.select': 'Auswählen …',
    'action.copy': 'Kopieren',
    'action.create': 'Erstellen',
    'action.refresh': 'Aktualisieren',
    'action.retry': 'Erneut versuchen',
    'action.run': 'Ausführen',

    // ── Common Labels ──────────────────────────────────────────────────
    'label.name': 'Name',
    'label.type': 'Typ',
    'label.created': 'Erstellt',

    // ── Server Table Headers ──────────────────────────────────────────
    'table.type': 'Typ',

    // ── Catch-all Page ────────────────────────────────────────────────
    'page.adminOnly.title': 'Web-Panel nur für Admins',
    'page.adminOnly.text': 'Bitte den Desktop-Client nutzen.',
    'page.notFound.title': 'Seite nicht gefunden',
    'page.notFound.back': 'Zur Benutzerverwaltung',

    // ── Users Page ────────────────────────────────────────────────────
    'page.users.title': 'Benutzer',
    'page.users.subtitle': 'Zugriffsverwaltung',
    'page.users.add': '+ Benutzer',
    'page.users.empty': 'Keine Benutzer vorhanden.',
    'page.users.me': '(ich)',
    'page.users.noServers': 'Keine Server vorhanden.',
    'page.users.serverLoadFailed': 'Serverliste konnte nicht geladen werden.',
    'page.users.username': 'Benutzername',
    'page.users.role': 'Rolle',
    'page.users.enrollToken': 'Registrierungs-Token',

    // ── Enrollment Token Modal ────────────────────────────────────────
    'modal.enrollToken.title': 'Registrierungs-Token für {username}',
    'modal.enrollToken.validity': 'Gültigkeit',
    'modal.enrollToken.ttl10m': '10 Minuten',
    'modal.enrollToken.ttl1h': '1 Stunde',
    'modal.enrollToken.ttl24h': '24 Stunden',
    'modal.enrollToken.issue': 'Ausstellen',
    'modal.enrollToken.hint':
      'Das Token gilt einmalig und wird nur jetzt angezeigt. Der Benutzer löst es im Desktop-Client unter „Gerät mit Token registrieren“ ein.',
    'modal.enrollToken.validUntil': 'Gültig bis {time}',

    // ── User Modal ────────────────────────────────────────────────────
    'modal.user.title': 'Benutzer bearbeiten',
    'modal.user.titleNew': 'Neuer Benutzer',
    'modal.user.username': 'Benutzername *',
    'modal.user.password': 'Passwort *',
    'modal.user.passwordEdit': 'Neues Passwort (leer = unverändert)',
    'modal.user.adminRights': 'Admin-Rechte',
    'modal.user.assignServers': 'Server zuweisen (FRP-Zugriff)',
    'modal.user.passwordRequired': 'Passwort erforderlich',

    // ── User Toasts ───────────────────────────────────────────────────
    'toast.user.saved': 'Benutzer gespeichert',
    'toast.user.ownPasswordChanged':
      'Eigenes Passwort geändert – bitte mit dem neuen Passwort anmelden.',
    'toast.user.created': 'Benutzer erstellt',
    'toast.user.deleted': 'Benutzer gelöscht',
    'confirm.user.delete': 'Benutzer \u201E{name}\u201C wirklich löschen?',

    // ── Audit ──────────────────────────────────────────────────────────
    'page.audit.title': 'Audit-Log',
    'page.audit.subtitle':
      'Wer hat wann was getan — Verbindungen, Zugriffe, Anmeldungen und Änderungen.',
    'page.audit.empty': 'Keine Audit-Einträge gefunden.',
    'page.audit.loading': 'Lädt …',
    'page.audit.filter.search': 'Suche (Actor/Objekt)',
    'page.audit.filter.action': 'Aktion (z. B. connection.created)',
    'page.audit.filter.actorType': 'Actor-Typ',
    'page.audit.filter.allActors': 'Alle Actors',
    'page.audit.filter.apply': 'Filtern',
    'page.audit.filter.reset': 'Zurücksetzen',
    'page.audit.col.time': 'Zeit',
    'page.audit.col.actor': 'Actor',
    'page.audit.col.action': 'Aktion',
    'page.audit.col.object': 'Objekt',
    'page.audit.col.detail': 'Detail',
    'page.audit.col.ip': 'IP',
    'page.audit.col.status': 'Status',
    'page.audit.truncated': 'Nur die neuesten {n} Einträge — Filter verfeinern für ältere.',

    // ── Certificates ───────────────────────────────────────────────────
    'page.certificates.title': 'Zertifikate',
    'page.certificates.subtitle':
      'Wann die Zertifikate der Infrastruktur und der Agenten ablaufen — gelb unter 30, rot unter 7 Tagen; die Root gelb unter 365, rot unter 120 Tagen.',
    'page.certificates.loading': 'Lädt …',
    'page.certificates.infra': 'Infrastruktur',
    'page.certificates.agents': 'Agenten',
    'page.certificates.infra.empty':
      'Keine Daten — der ca-issuer hat bei seinem letzten Start keine Zertifikate eingetragen.',
    'page.certificates.agents.empty': 'Kein Agent mit gültigem Zertifikat.',
    'page.certificates.col.name': 'Name',
    'page.certificates.col.subject': 'Subject',
    'page.certificates.col.server': 'Server',
    'page.certificates.col.notAfter': 'Gültig bis',
    'page.certificates.col.daysLeft': 'Resttage',
    'page.certificates.col.status': 'Status',
    'page.certificates.status.ok': 'OK',
    'page.certificates.status.warning': 'Bald fällig',
    'page.certificates.status.critical': 'Kritisch',
    'page.certificates.expired': 'abgelaufen',

    // ── Notifications Page (R-1531) ───────────────────────────────────
    'page.notify.title': 'Benachrichtigungen',
    'page.notify.subtitle':
      'Mail-Relay, Telegram-Bot und freigegebene Netze für Server, Scheduler und Monitoring.',
    'page.notify.loading': 'Lädt …',
    'page.notify.loadFailed': 'Die Einstellungen ließen sich nicht laden.',
    'page.notify.channels': 'Kanäle',
    'page.notify.smtpHost': 'SMTP-Host',
    'page.notify.smtpPort': 'SMTP-Port',
    'page.notify.smtpUser': 'SMTP-Benutzer',
    'page.notify.smtpPassword': 'SMTP-Passwort',
    'page.notify.smtpFrom': 'Absender',
    'page.notify.telegramToken': 'Telegram-Bot-Token',
    'page.notify.privateTargets': 'Private Ziel-Netze',
    'page.notify.privateTargets.hint':
      'CIDR, durch Komma getrennt; öffnet diese Netze für ntfy und Webhooks.',
    'page.notify.fromEnv': 'Leer: aus .env – {value}',
    'page.notify.fromEnvSecret': 'Leer: aus .env',
    'page.notify.notSet': 'Leer: nicht gesetzt',
    'page.notify.secretSet': 'gespeichert – leer lassen zum Behalten',
    'page.notify.secretClear': 'Gespeicherten Wert löschen',
    'page.notify.hostChange':
      'Ein neuer Host ohne neues Passwort verwirft das gespeicherte Passwort.',
    'page.notify.portInvalid': 'Port: eine Zahl von 1 bis 65535',
    'page.notify.unreadable':
      'Mit dem aktuellen SECRET_KEY nicht lesbar: {fields}. Bis zur Neueingabe gilt die .env.',
    'page.notify.updated': 'Zuletzt geändert {at} von {by}',
    'page.notify.saved': 'Kanäle gespeichert',
    'page.notify.test': 'Test-Versand',
    'page.notify.test.channel': 'Kanal',
    'page.notify.test.target': 'Ziel',
    'page.notify.test.target.hint':
      'E-Mail-Adresse oder Telegram-Chat-ID; der Test nutzt die gespeicherten Einstellungen',
    'page.notify.test.send': 'Test senden',
    'page.notify.test.sent': 'Testnachricht über {channel} gesendet',
    'page.notify.channel.email': 'E-Mail',
    'page.notify.channel.telegram': 'Telegram',
    'page.notify.design': 'Mail-Design',
    'page.notify.design.hint':
      'Leere Felder: Standard wie bisher (reiner Text, Betreff ohne Präfix). Platzhalter: {list}',
    'page.notify.subjectPrefix': 'Betreff-Präfix',
    'page.notify.fromName': 'Absendername',
    'page.notify.html': 'HTML-Teil',
    'page.notify.html.hint':
      'Werte aus Meldungen werden escaped; Bilder nur als {{logo}} (eingebettet), externe Quellen lädt die Vorschau nicht.',
    'page.notify.text': 'Text-Teil',
    'page.notify.text.hint': 'Leer: der Meldungstext',
    'page.notify.logo': 'Logo',
    'page.notify.logo.hint': 'PNG oder JPEG, höchstens 200 KB; im HTML-Teil als {{logo}}',
    'page.notify.logo.set': 'Logo gespeichert ({type})',
    'page.notify.logo.none': 'Kein Logo',
    'page.notify.logo.upload': 'Logo hochladen',
    'page.notify.logo.remove': 'Logo entfernen',
    'page.notify.logo.tooLarge': 'Das Logo ist größer als 200 KB.',
    'page.notify.logo.saved': 'Logo gespeichert',
    'page.notify.logo.removed': 'Logo entfernt',
    'page.notify.preview': 'Vorschau',
    'page.notify.preview.subject': 'Betreff',
    'page.notify.preview.from': 'Absender',
    'page.notify.preview.text': 'Text-Teil',
    'page.notify.preview.noHtml': 'Kein HTML-Teil: die Mail geht als reiner Text.',
    'page.notify.preview.frame': 'Vorschau des HTML-Teils',
    'page.notify.design.saved': 'Mail-Design gespeichert',
    'page.notify.design.reset': 'Auf Standard zurücksetzen',
    'page.notify.design.resetConfirm':
      'Mail-Design samt Logo auf den Standard zurücksetzen? Die Mails gehen dann wieder als reiner Text.',
    'page.notify.design.resetDone': 'Mail-Design zurückgesetzt',
    'page.notify.design.test.target': 'Empfänger-Adresse',
    'page.notify.design.test.hint': 'Test-Mail im gespeicherten Design',

    // ── API-Keys Page ─────────────────────────────────────────────────
    'page.apikeys.title': 'API-Keys',
    'page.apikeys.subtitle': 'Programmatischer Zugriff (z. B. Client-Sync)',
    'page.apikeys.add': '+ API-Key',
    'page.apikeys.empty': 'Keine API-Keys vorhanden.',
    'page.apikeys.permission': 'Berechtigung',
    'page.apikeys.readWrite': 'Lesen & Schreiben',
    'page.apikeys.readOnly': 'Nur lesen',

    // ── API-Key Modal ─────────────────────────────────────────────────
    'modal.apikey.titleNew': 'Neuer API-Key',
    'modal.apikey.titleReveal': 'API-Key erstellt',
    'modal.apikey.revealHint': 'Dieser Schlüssel wird nur einmal angezeigt. Kopiere ihn jetzt.',
    'toast.copied': 'In Zwischenablage kopiert',
    'toast.copyFailed': 'Kopieren fehlgeschlagen',
    'toast.apikey.deleted': 'API-Key gelöscht',
    'confirm.apikey.delete': 'API-Key \u201E{name}\u201C wirklich löschen?',

    // ── Hooks Page ────────────────────────────────────────────────────
    'page.hooks.title': 'Hooks',
    'page.hooks.subtitle': 'Webhooks, Event-Hooks und Scheduled Hooks',
    'page.hooks.add': '+ Hook',
    'page.hooks.empty': 'Keine Hooks vorhanden.',
    'page.hooks.lastRun': 'Letzter Lauf',
    'page.hooks.next': 'Nächster: {time}',
    'page.hooks.active': 'Aktiv',
    'page.hooks.rotateToken': 'Token rotieren',

    // ── Hook Events ───────────────────────────────────────────────────
    'hook.event.connection.created': 'Verbindung erstellt',
    'hook.event.connection.updated': 'Verbindung geändert',
    'hook.event.connection.deleted': 'Verbindung gelöscht',
    'hook.event.connections.imported': 'Verbindungen importiert',
    'hook.event.user.created': 'Benutzer erstellt',
    'hook.event.user.deleted': 'Benutzer gelöscht',
    'hook.event.user.promoted': 'Benutzer zum Admin hochgestuft',
    'hook.event.server.created': 'Server erstellt',
    'hook.event.server.updated': 'Server geändert',
    'hook.event.server.deleted': 'Server gelöscht',
    'hook.event.server.startup': 'App gestartet',
    'hook.event.frp.config.created': 'FRP-Config erstellt',
    'hook.event.frp.config.updated': 'FRP-Config geändert',
    'hook.event.frp.config.deleted': 'FRP-Config gelöscht',
    'hook.event.frp.tunnel.created': 'FRP-Tunnel erstellt',
    'hook.event.frp.tunnel.updated': 'FRP-Tunnel geändert',
    'hook.event.frp.tunnel.deleted': 'FRP-Tunnel gelöscht',
    'hook.event.playbook.created': 'Playbook erstellt',
    'hook.event.playbook.updated': 'Playbook geändert',
    'hook.event.playbook.deleted': 'Playbook gelöscht',
    'hook.event.alert.triggered': 'Monitoring-Alert (critical)',

    // ── Hook Script Help ──────────────────────────────────────────────
    'hook.scriptHelp.webhook': 'Kontext: `payload`, `headers`, `params`',
    'hook.scriptHelp.event': 'Kontext: `event_type`, `event_data`',
    'hook.scriptHelp.schedule': 'Kontext: `triggered_at`, `last_run`',
    'hook.scriptHelp.base':
      'Verfügbar: `load_connections()`, `save_connections(list)`, `uuid4()`, `result`, `logs`, `log(msg)` – `import` erlaubt',

    // ── Hook Modal ────────────────────────────────────────────────────
    'modal.hook.title': 'Hook bearbeiten',
    'modal.hook.titleNew': 'Neuer Hook',
    'modal.hook.description': 'Beschreibung',
    'modal.hook.descPlaceholder': 'Optionale Beschreibung',
    'modal.hook.type': 'Typ *',
    'modal.hook.typeWebhook': 'Webhook – per HTTP-Call auslösen',
    'modal.hook.typeEvent': 'Event-Hook – bei internem Ereignis',
    'modal.hook.typeSchedule': 'Scheduled Hook – nach Zeitplan',
    'modal.hook.events': 'Events *',
    'modal.hook.interval': 'Intervall *',
    'modal.hook.interval5m': 'Alle 5 Minuten',
    'modal.hook.interval15m': 'Alle 15 Minuten',
    'modal.hook.interval30m': 'Alle 30 Minuten',
    'modal.hook.interval1h': 'Jede Stunde',
    'modal.hook.interval6h': 'Alle 6 Stunden',
    'modal.hook.interval12h': 'Alle 12 Stunden',
    'modal.hook.interval24h': 'Jeden Tag',
    'modal.hook.intervalCustom': 'Cron-Ausdruck…',
    'modal.hook.cron': 'Cron-Ausdruck',
    'modal.hook.cronFormat':
      'Format: Minute Stunde Tag Monat Wochentag (Wochentag: 0 und 7 = Sonntag, 1 = Montag), Zeiten in UTC',
    'modal.hook.script': 'Script *',
    'modal.hook.scriptPlaceholder': '# Python-Script hier eingeben',
    'modal.hook.selectEvent': 'Bitte mindestens ein Event auswählen',
    'modal.hook.selectInterval': 'Bitte ein Intervall angeben',

    // ── Hook Toasts ───────────────────────────────────────────────────
    'toast.hook.saved': 'Hook gespeichert',
    'toast.hook.created': 'Hook erstellt',
    'toast.hook.deleted': 'Hook gelöscht',
    'toast.hook.running': 'Hook wird ausgeführt…',
    'toast.hook.tokenCopied': 'Token kopiert',
    'toast.hook.tokenGenerated': 'Neuer Token generiert',
    'confirm.hook.delete': 'Hook \u201E{name}\u201C wirklich löschen?',
    'confirm.hook.rotateToken':
      'Token fuer \u201E{name}\u201C wirklich neu generieren? Der alte Token wird ungueltig.',
    'hook.result.title': 'Ergebnis: {name}',
    'hook.webhookToken.title': 'Webhook-Token',
    'hook.webhookToken.hint': 'Dieser Token wird nur einmal angezeigt. Kopiere ihn jetzt.',
    'hook.webhookToken.triggerCmd': 'Aufruf (Token im Header, nicht in der URL):',
    'hook.webhookToken.caHint':
      'Der Port zeichnet mit der internen CA des Servers. Eine externe CI pinnt sie mit --cacert, statt -k zu nehmen.',

    // ── FRP Page ──────────────────────────────────────────────────────
    'page.frp.title': 'FRP Tunnels',
    'page.frp.subtitle': 'Tunnel-Konfigurationen verwalten und TOML-Configs generieren',
    'page.frp.noConfig':
      'Noch keine FRP-Server Konfiguration vorhanden. Klicke auf "Konfigurieren" um zu starten.',
    'page.frp.mtlsActive': 'Immer aktiv',
    'page.frp.editConfig': 'Konfiguration bearbeiten',
    'page.frp.createConfig': 'Konfigurieren',
    'page.frp.bulkZip': 'Alle als ZIP',
    'page.frp.status': 'Status',

    // ── FRP Supervisor (one text per code the server sends) ──────────
    'page.frp.supervisor.title': 'Zustand des frps',
    'page.frp.supervisor.label.state': 'Zustand',
    'page.frp.supervisor.label.reason': 'Grund',
    'page.frp.supervisor.label.since': 'Seit',
    'page.frp.supervisor.label.lastEvent': 'Letztes Ereignis',
    'page.frp.supervisor.stale':
      'Der frps-Supervisor antwortet nicht, die Angaben können veraltet sein.',
    'page.frp.supervisor.unavailable': 'Zustand nicht verfügbar.',
    'page.frp.supervisor.state.waiting': 'Wartet, frps läuft nicht',
    'page.frp.supervisor.state.running': 'Läuft',
    'page.frp.supervisor.state.degraded': 'Läuft mit der letzten gültigen Konfiguration',
    'page.frp.supervisor.state.stopped': 'Gestoppt',
    'page.frp.supervisor.state.crashloop': 'Bricht wiederholt ab',
    'page.frp.supervisor.state.missing': 'Kein Status vorhanden',
    'page.frp.supervisor.state.unreadable': 'Status nicht lesbar',
    'page.frp.supervisor.state.unknown': 'Unbekannter Zustand',
    'page.frp.supervisor.reason.none': 'Kein Fehler',
    'page.frp.supervisor.reason.config_missing': 'Keine FRP-Konfiguration',
    'page.frp.supervisor.reason.token_invalid': 'Auth-Token-Einstellung ungültig',
    'page.frp.supervisor.reason.tls_not_forced': 'TLS ist nicht erzwungen',
    'page.frp.supervisor.reason.cert_paths': 'Zertifikatspfade stimmen nicht',
    'page.frp.supervisor.reason.cert_missing': 'Zertifikat fehlt oder ist unvollständig',
    'page.frp.supervisor.reason.cert_expired': 'Zertifikat abgelaufen',
    'page.frp.supervisor.reason.cert_key_mismatch': 'Zertifikat passt nicht zum Schlüssel',
    'page.frp.supervisor.reason.verify_failed': 'Konfiguration ungültig',
    'page.frp.supervisor.reason.input_unreadable': 'Eingabedatei nicht lesbar oder zu groß',
    'page.frp.supervisor.reason.input_unstable': 'Eingabe ändert sich laufend',
    'page.frp.supervisor.reason.processes_left': 'Frühere frps-Prozesse laufen noch',
    'page.frp.supervisor.reason.unknown': 'Unbekannter Grund',
    'page.frp.supervisor.event.started': 'Gestartet',
    'page.frp.supervisor.event.applied': 'Änderung übernommen, neu gestartet',
    'page.frp.supervisor.event.rejected': 'Änderung abgelehnt',
    'page.frp.supervisor.event.stopped': 'Gestoppt, Konfiguration entfernt',
    'page.frp.supervisor.event.crashed': 'Wiederholt abgebrochen',
    'page.frp.supervisor.event.copy_changed': 'Arbeitskopie verändert, verworfen',
    'page.frp.supervisor.event.start_refused': 'Start verweigert, frühere Prozesse laufen noch',
    'page.frp.supervisor.event.unknown': 'Unbekanntes Ereignis',

    // ── FRP Config Modal ──────────────────────────────────────────────
    'modal.frpConfig.title': 'FRP-Server bearbeiten',
    'modal.frpConfig.titleNew': 'Neue FRP-Server Konfiguration',
    'modal.frpConfig.serverAddr': 'Server-Adresse *',
    'modal.frpConfig.bindPort': 'Bind Port',
    'modal.frpConfig.vhostPort': 'vHost HTTPS Port',
    'modal.frpConfig.authToken': 'Auth Token',
    'modal.frpConfig.authTokenPlaceholder': 'wird auto-generiert',
    'modal.frpConfig.subdomainHost': 'Subdomain Host',
    'modal.frpConfig.maxPorts': 'Max Ports/Client',
    'modal.frpConfig.dashPort': 'Dashboard Port',
    'modal.frpConfig.dashUser': 'Dashboard User',
    'modal.frpConfig.dashPass': 'Dashboard Passwort',
    'modal.frpConfig.bindPortMismatch':
      'Der Stack veröffentlicht frps auf Port {port} (FRP_BIND_PORT). Mit einem anderen Bind Port ist frps von außen nicht erreichbar.',
    'modal.frpConfig.confirm.restart':
      'Speichern startet den FRP-Server neu, alle Tunnel sind einige Sekunden getrennt.',
    'modal.frpConfig.confirm.newToken':
      'Mit dem neuen Token verbinden sich Agent-Tunnel erst nach bis zu ~5 Minuten wieder.',

    // ── FRP Toasts ────────────────────────────────────────────────────
    'toast.frpConfig.saved': 'FRP-Config gespeichert',
    'toast.frpConfig.created': 'FRP-Config erstellt',
    'toast.frp.zipDownloaded': 'ZIP heruntergeladen',

    // ── FRP Status ────────────────────────────────────────────────────
    'frp.status.title': 'frps Tunnel-Status',
    'frp.status.unreachable': 'frps nicht erreichbar: {error}',
    'frp.status.noProxies': 'Keine aktiven Proxies auf dem frps-Server.',
    'frp.status.connections': 'Verbindungen',
    'frp.status.state': 'Zustand',

    // ── FRP Provisioning ──────────────────────────────────────────────
    'state.loading': 'Wird geladen...',
    'state.loadFailed': 'Laden fehlgeschlagen: {error}',
  },

  en: {
    'error.generic': 'Error',
    'error.timeout': 'Request timed out: the server did not answer in time.',
    'error.unreachable': 'The server cannot be reached right now. You stay signed in.',
    // ── Login ──────────────────────────────────────────────────────────
    'login.username': 'Username',
    'login.password': 'Password',
    'login.submit': 'Sign in',
    'login.failed': 'Login failed',
    'toast.session.idle': 'Signed out after {minutes} minutes without activity.',
    'toast.kind.success': 'Success',
    'toast.kind.error': 'Error',
    'toast.kind.info': 'Notice',
    'toast.logout.unconfirmed':
      'The server did not confirm the sign-out. It is retried the next time the page loads.',

    // ── Nav ────────────────────────────────────────────────────────────
    'nav.users': 'Users',
    'nav.apikeys': 'API Keys',
    'nav.hooks': 'Hooks',
    'nav.frp': 'FRP Tunnels',
    'nav.notifications': 'Notifications',
    'nav.certificates': 'Certificates',
    'nav.audit': 'Audit log',
    'nav.logout': 'Sign out',
    'theme.toggle': 'Toggle theme',

    // ── Roles ──────────────────────────────────────────────────────────
    'role.admin': 'Admin',
    'role.user': 'User',

    // ── Common Actions ─────────────────────────────────────────────────
    'action.save': 'Save',
    'action.cancel': 'Cancel',
    'action.confirm': 'Confirm',
    'confirm.title': 'Confirm',
    'action.delete': 'Delete',
    'action.edit': 'Edit',
    'action.close': 'Close',
    'modal.guard.form': 'Close the dialog? Your input will be lost.',
    'modal.guard.confirm': 'Close anyway',
    'modal.guard.secret': 'Close the dialog? The key will not be shown again.',
    'ui.search': 'Search',
    'ui.clear': 'Clear',
    'ui.select': 'Choose …',
    'action.copy': 'Copy',
    'action.create': 'Create',
    'action.refresh': 'Refresh',
    'action.retry': 'Try again',
    'action.run': 'Run',

    // ── Common Labels ──────────────────────────────────────────────────
    'label.name': 'Name',
    'label.type': 'Type',
    'label.created': 'Created',

    // ── Server Table Headers ──────────────────────────────────────────
    'table.type': 'Type',

    // ── Catch-all Page ────────────────────────────────────────────────
    'page.adminOnly.title': 'Web panel for admins only',
    'page.adminOnly.text': 'Please use the desktop client.',
    'page.notFound.title': 'Page not found',
    'page.notFound.back': 'Go to user management',

    // ── Users Page ────────────────────────────────────────────────────
    'page.users.title': 'Users',
    'page.users.subtitle': 'Access management',
    'page.users.add': '+ User',
    'page.users.empty': 'No users available.',
    'page.users.me': '(me)',
    'page.users.noServers': 'No servers available.',
    'page.users.serverLoadFailed': 'Could not load the server list.',
    'page.users.username': 'Username',
    'page.users.role': 'Role',
    'page.users.enrollToken': 'Enrollment token',

    // ── Enrollment Token Modal ────────────────────────────────────────
    'modal.enrollToken.title': 'Enrollment token for {username}',
    'modal.enrollToken.validity': 'Valid for',
    'modal.enrollToken.ttl10m': '10 minutes',
    'modal.enrollToken.ttl1h': '1 hour',
    'modal.enrollToken.ttl24h': '24 hours',
    'modal.enrollToken.issue': 'Issue',
    'modal.enrollToken.hint':
      'The token works once and is shown only now. The user redeems it in the desktop client under “Enroll this device with a token”.',
    'modal.enrollToken.validUntil': 'Valid until {time}',

    // ── User Modal ────────────────────────────────────────────────────
    'modal.user.title': 'Edit user',
    'modal.user.titleNew': 'New user',
    'modal.user.username': 'Username *',
    'modal.user.password': 'Password *',
    'modal.user.passwordEdit': 'New password (empty = unchanged)',
    'modal.user.adminRights': 'Admin rights',
    'modal.user.assignServers': 'Assign servers (FRP access)',
    'modal.user.passwordRequired': 'Password required',

    // ── User Toasts ───────────────────────────────────────────────────
    'toast.user.saved': 'User saved',
    'toast.user.ownPasswordChanged': 'Your password was changed – sign in with the new password.',
    'toast.user.created': 'User created',
    'toast.user.deleted': 'User deleted',
    'confirm.user.delete': 'Really delete user "{name}"?',

    // ── Audit ──────────────────────────────────────────────────────────
    'page.audit.title': 'Audit log',
    'page.audit.subtitle': 'Who did what, and when — connections, access, logins and changes.',
    'page.audit.empty': 'No audit entries found.',
    'page.audit.loading': 'Loading …',
    'page.audit.filter.search': 'Search (actor/object)',
    'page.audit.filter.action': 'Action (e.g. connection.created)',
    'page.audit.filter.actorType': 'Actor type',
    'page.audit.filter.allActors': 'All actors',
    'page.audit.filter.apply': 'Filter',
    'page.audit.filter.reset': 'Reset',
    'page.audit.col.time': 'Time',
    'page.audit.col.actor': 'Actor',
    'page.audit.col.action': 'Action',
    'page.audit.col.object': 'Object',
    'page.audit.col.detail': 'Detail',
    'page.audit.col.ip': 'IP',
    'page.audit.col.status': 'Status',
    'page.audit.truncated': 'Showing the latest {n} entries — narrow the filters for older ones.',

    // ── Certificates ───────────────────────────────────────────────────
    'page.certificates.title': 'Certificates',
    'page.certificates.subtitle':
      'When the certificates of the infrastructure and the agents run out — yellow below 30, red below 7 days; the root yellow below 365, red below 120 days.',
    'page.certificates.loading': 'Loading …',
    'page.certificates.infra': 'Infrastructure',
    'page.certificates.agents': 'Agents',
    'page.certificates.infra.empty':
      'No data — the ca-issuer recorded no certificates at its last start.',
    'page.certificates.agents.empty': 'No agent with a valid certificate.',
    'page.certificates.col.name': 'Name',
    'page.certificates.col.subject': 'Subject',
    'page.certificates.col.server': 'Server',
    'page.certificates.col.notAfter': 'Valid until',
    'page.certificates.col.daysLeft': 'Days left',
    'page.certificates.col.status': 'Status',
    'page.certificates.status.ok': 'OK',
    'page.certificates.status.warning': 'Due soon',
    'page.certificates.status.critical': 'Critical',
    'page.certificates.expired': 'expired',

    // ── Notifications Page (R-1531) ───────────────────────────────────
    'page.notify.title': 'Notifications',
    'page.notify.subtitle':
      'Mail relay, Telegram bot and opened networks for server, scheduler and monitoring.',
    'page.notify.loading': 'Loading …',
    'page.notify.loadFailed': 'The settings could not be loaded.',
    'page.notify.channels': 'Channels',
    'page.notify.smtpHost': 'SMTP host',
    'page.notify.smtpPort': 'SMTP port',
    'page.notify.smtpUser': 'SMTP user',
    'page.notify.smtpPassword': 'SMTP password',
    'page.notify.smtpFrom': 'Sender',
    'page.notify.telegramToken': 'Telegram bot token',
    'page.notify.privateTargets': 'Private target networks',
    'page.notify.privateTargets.hint':
      'CIDR, comma-separated; opens these networks to ntfy and webhooks.',
    'page.notify.fromEnv': 'Empty: from .env – {value}',
    'page.notify.fromEnvSecret': 'Empty: from .env',
    'page.notify.notSet': 'Empty: not set',
    'page.notify.secretSet': 'stored – leave empty to keep it',
    'page.notify.secretClear': 'Delete the stored value',
    'page.notify.hostChange': 'A new host without a new password drops the stored password.',
    'page.notify.portInvalid': 'Port: a number from 1 to 65535',
    'page.notify.unreadable':
      'Unreadable with the current SECRET_KEY: {fields}. The .env applies until they are entered again.',
    'page.notify.updated': 'Last changed {at} by {by}',
    'page.notify.saved': 'Channels saved',
    'page.notify.test': 'Test message',
    'page.notify.test.channel': 'Channel',
    'page.notify.test.target': 'Target',
    'page.notify.test.target.hint':
      'E-mail address or Telegram chat ID; the test uses the saved settings',
    'page.notify.test.send': 'Send test',
    'page.notify.test.sent': 'Test message sent over {channel}',
    'page.notify.channel.email': 'E-mail',
    'page.notify.channel.telegram': 'Telegram',
    'page.notify.design': 'Mail design',
    'page.notify.design.hint':
      'Empty fields: the default as before (plain text, subject without prefix). Placeholders: {list}',
    'page.notify.subjectPrefix': 'Subject prefix',
    'page.notify.fromName': 'Sender name',
    'page.notify.html': 'HTML part',
    'page.notify.html.hint':
      'Values from messages are escaped; images only as {{logo}} (embedded), the preview loads no external sources.',
    'page.notify.text': 'Text part',
    'page.notify.text.hint': 'Empty: the message text',
    'page.notify.logo': 'Logo',
    'page.notify.logo.hint': 'PNG or JPEG, at most 200 KB; in the HTML part as {{logo}}',
    'page.notify.logo.set': 'Logo stored ({type})',
    'page.notify.logo.none': 'No logo',
    'page.notify.logo.upload': 'Upload logo',
    'page.notify.logo.remove': 'Remove logo',
    'page.notify.logo.tooLarge': 'The logo is larger than 200 KB.',
    'page.notify.logo.saved': 'Logo saved',
    'page.notify.logo.removed': 'Logo removed',
    'page.notify.preview': 'Preview',
    'page.notify.preview.subject': 'Subject',
    'page.notify.preview.from': 'Sender',
    'page.notify.preview.text': 'Text part',
    'page.notify.preview.noHtml': 'No HTML part: the mail goes out as plain text.',
    'page.notify.preview.frame': 'Preview of the HTML part',
    'page.notify.design.saved': 'Mail design saved',
    'page.notify.design.reset': 'Reset to default',
    'page.notify.design.resetConfirm':
      'Reset the mail design and logo to the default? Mails then go out as plain text again.',
    'page.notify.design.resetDone': 'Mail design reset',
    'page.notify.design.test.target': 'Recipient address',
    'page.notify.design.test.hint': 'Test mail in the saved design',

    // ── API-Keys Page ─────────────────────────────────────────────────
    'page.apikeys.title': 'API Keys',
    'page.apikeys.subtitle': 'Programmatic access (e.g. client sync)',
    'page.apikeys.add': '+ API Key',
    'page.apikeys.empty': 'No API keys available.',
    'page.apikeys.permission': 'Permission',
    'page.apikeys.readWrite': 'Read & Write',
    'page.apikeys.readOnly': 'Read only',

    // ── API-Key Modal ─────────────────────────────────────────────────
    'modal.apikey.titleNew': 'New API Key',
    'modal.apikey.titleReveal': 'API Key created',
    'modal.apikey.revealHint': 'This key will only be shown once. Copy it now.',
    'toast.copied': 'Copied to clipboard',
    'toast.copyFailed': 'Copy failed',
    'toast.apikey.deleted': 'API key deleted',
    'confirm.apikey.delete': 'Really delete API key "{name}"?',

    // ── Hooks Page ────────────────────────────────────────────────────
    'page.hooks.title': 'Hooks',
    'page.hooks.subtitle': 'Webhooks, event hooks and scheduled hooks',
    'page.hooks.add': '+ Hook',
    'page.hooks.empty': 'No hooks available.',
    'page.hooks.lastRun': 'Last run',
    'page.hooks.next': 'Next: {time}',
    'page.hooks.active': 'Active',
    'page.hooks.rotateToken': 'Rotate token',

    // ── Hook Events ───────────────────────────────────────────────────
    'hook.event.connection.created': 'Connection created',
    'hook.event.connection.updated': 'Connection updated',
    'hook.event.connection.deleted': 'Connection deleted',
    'hook.event.connections.imported': 'Connections imported',
    'hook.event.user.created': 'User created',
    'hook.event.user.deleted': 'User deleted',
    'hook.event.user.promoted': 'User promoted to admin',
    'hook.event.server.created': 'Server created',
    'hook.event.server.updated': 'Server updated',
    'hook.event.server.deleted': 'Server deleted',
    'hook.event.server.startup': 'App started',
    'hook.event.frp.config.created': 'FRP config created',
    'hook.event.frp.config.updated': 'FRP config updated',
    'hook.event.frp.config.deleted': 'FRP config deleted',
    'hook.event.frp.tunnel.created': 'FRP tunnel created',
    'hook.event.frp.tunnel.updated': 'FRP tunnel updated',
    'hook.event.frp.tunnel.deleted': 'FRP tunnel deleted',
    'hook.event.playbook.created': 'Playbook created',
    'hook.event.playbook.updated': 'Playbook updated',
    'hook.event.playbook.deleted': 'Playbook deleted',
    'hook.event.alert.triggered': 'Monitoring alert (critical)',

    // ── Hook Script Help ──────────────────────────────────────────────
    'hook.scriptHelp.webhook': 'Context: `payload`, `headers`, `params`',
    'hook.scriptHelp.event': 'Context: `event_type`, `event_data`',
    'hook.scriptHelp.schedule': 'Context: `triggered_at`, `last_run`',
    'hook.scriptHelp.base':
      'Available: `load_connections()`, `save_connections(list)`, `uuid4()`, `result`, `logs`, `log(msg)` – `import` allowed',

    // ── Hook Modal ────────────────────────────────────────────────────
    'modal.hook.title': 'Edit hook',
    'modal.hook.titleNew': 'New hook',
    'modal.hook.description': 'Description',
    'modal.hook.descPlaceholder': 'Optional description',
    'modal.hook.type': 'Type *',
    'modal.hook.typeWebhook': 'Webhook – trigger via HTTP call',
    'modal.hook.typeEvent': 'Event hook – on internal event',
    'modal.hook.typeSchedule': 'Scheduled hook – on schedule',
    'modal.hook.events': 'Events *',
    'modal.hook.interval': 'Interval *',
    'modal.hook.interval5m': 'Every 5 minutes',
    'modal.hook.interval15m': 'Every 15 minutes',
    'modal.hook.interval30m': 'Every 30 minutes',
    'modal.hook.interval1h': 'Every hour',
    'modal.hook.interval6h': 'Every 6 hours',
    'modal.hook.interval12h': 'Every 12 hours',
    'modal.hook.interval24h': 'Every day',
    'modal.hook.intervalCustom': 'Cron expression…',
    'modal.hook.cron': 'Cron expression',
    'modal.hook.cronFormat':
      'Format: Minute Hour Day Month Weekday (weekday: 0 and 7 = Sunday, 1 = Monday), times in UTC',
    'modal.hook.script': 'Script *',
    'modal.hook.scriptPlaceholder': '# Enter Python script here',
    'modal.hook.selectEvent': 'Please select at least one event',
    'modal.hook.selectInterval': 'Please specify an interval',

    // ── Hook Toasts ───────────────────────────────────────────────────
    'toast.hook.saved': 'Hook saved',
    'toast.hook.created': 'Hook created',
    'toast.hook.deleted': 'Hook deleted',
    'toast.hook.running': 'Running hook…',
    'toast.hook.tokenCopied': 'Token copied',
    'toast.hook.tokenGenerated': 'New token generated',
    'confirm.hook.delete': 'Really delete hook "{name}"?',
    'confirm.hook.rotateToken':
      'Really regenerate token for "{name}"? The old token will be invalidated.',
    'hook.result.title': 'Result: {name}',
    'hook.webhookToken.title': 'Webhook token',
    'hook.webhookToken.hint': 'This token will only be shown once. Copy it now.',
    'hook.webhookToken.triggerCmd': 'Trigger command (token in header, not URL):',
    'hook.webhookToken.caHint':
      "The port is signed by the server's internal CA. An external CI pins it with --cacert instead of using -k.",

    // ── FRP Page ──────────────────────────────────────────────────────
    'page.frp.title': 'FRP Tunnels',
    'page.frp.subtitle': 'Manage tunnel configurations and generate TOML configs',
    'page.frp.noConfig': 'No FRP server configuration yet. Click "Configure" to start.',
    'page.frp.mtlsActive': 'Always active',
    'page.frp.editConfig': 'Edit configuration',
    'page.frp.createConfig': 'Configure',
    'page.frp.bulkZip': 'All as ZIP',
    'page.frp.status': 'Status',

    // ── FRP Supervisor (one text per code the server sends) ──────────
    'page.frp.supervisor.title': 'frps state',
    'page.frp.supervisor.label.state': 'State',
    'page.frp.supervisor.label.reason': 'Reason',
    'page.frp.supervisor.label.since': 'Since',
    'page.frp.supervisor.label.lastEvent': 'Last event',
    'page.frp.supervisor.stale':
      'The frps supervisor is not responding; the details may be out of date.',
    'page.frp.supervisor.unavailable': 'State not available.',
    'page.frp.supervisor.state.waiting': 'Waiting, frps is not running',
    'page.frp.supervisor.state.running': 'Running',
    'page.frp.supervisor.state.degraded': 'Running on the last valid configuration',
    'page.frp.supervisor.state.stopped': 'Stopped',
    'page.frp.supervisor.state.crashloop': 'Exits repeatedly',
    'page.frp.supervisor.state.missing': 'No status available',
    'page.frp.supervisor.state.unreadable': 'Status unreadable',
    'page.frp.supervisor.state.unknown': 'Unknown state',
    'page.frp.supervisor.reason.none': 'No error',
    'page.frp.supervisor.reason.config_missing': 'No FRP configuration',
    'page.frp.supervisor.reason.token_invalid': 'Auth token setting invalid',
    'page.frp.supervisor.reason.tls_not_forced': 'TLS is not enforced',
    'page.frp.supervisor.reason.cert_paths': 'Certificate paths do not match',
    'page.frp.supervisor.reason.cert_missing': 'Certificate missing or incomplete',
    'page.frp.supervisor.reason.cert_expired': 'Certificate expired',
    'page.frp.supervisor.reason.cert_key_mismatch': 'Certificate does not match the key',
    'page.frp.supervisor.reason.verify_failed': 'Configuration invalid',
    'page.frp.supervisor.reason.input_unreadable': 'Input file unreadable or too large',
    'page.frp.supervisor.reason.input_unstable': 'Input keeps changing',
    'page.frp.supervisor.reason.processes_left': 'Earlier frps processes are still running',
    'page.frp.supervisor.reason.unknown': 'Unknown reason',
    'page.frp.supervisor.event.started': 'Started',
    'page.frp.supervisor.event.applied': 'Change applied, restarted',
    'page.frp.supervisor.event.rejected': 'Change rejected',
    'page.frp.supervisor.event.stopped': 'Stopped, configuration removed',
    'page.frp.supervisor.event.crashed': 'Exited repeatedly',
    'page.frp.supervisor.event.copy_changed': 'Working copy changed, discarded',
    'page.frp.supervisor.event.start_refused': 'Start refused, earlier processes still running',
    'page.frp.supervisor.event.unknown': 'Unknown event',

    // ── FRP Config Modal ──────────────────────────────────────────────
    'modal.frpConfig.title': 'Edit FRP server',
    'modal.frpConfig.titleNew': 'New FRP server configuration',
    'modal.frpConfig.serverAddr': 'Server address *',
    'modal.frpConfig.bindPort': 'Bind port',
    'modal.frpConfig.vhostPort': 'vHost HTTPS port',
    'modal.frpConfig.authToken': 'Auth token',
    'modal.frpConfig.authTokenPlaceholder': 'auto-generated',
    'modal.frpConfig.subdomainHost': 'Subdomain host',
    'modal.frpConfig.maxPorts': 'Max ports/client',
    'modal.frpConfig.dashPort': 'Dashboard port',
    'modal.frpConfig.dashUser': 'Dashboard user',
    'modal.frpConfig.dashPass': 'Dashboard password',
    'modal.frpConfig.bindPortMismatch':
      'The stack publishes frps on port {port} (FRP_BIND_PORT). With a different bind port, frps cannot be reached from outside.',
    'modal.frpConfig.confirm.restart':
      'Saving restarts the FRP server; all tunnels are disconnected for a few seconds.',
    'modal.frpConfig.confirm.newToken':
      'With the new token, agent tunnels take up to ~5 minutes to reconnect.',

    // ── FRP Toasts ────────────────────────────────────────────────────
    'toast.frpConfig.saved': 'FRP config saved',
    'toast.frpConfig.created': 'FRP config created',
    'toast.frp.zipDownloaded': 'ZIP downloaded',

    // ── FRP Status ────────────────────────────────────────────────────
    'frp.status.title': 'frps Tunnel Status',
    'frp.status.unreachable': 'frps not reachable: {error}',
    'frp.status.noProxies': 'No active proxies on the frps server.',
    'frp.status.connections': 'Connections',
    'frp.status.state': 'State',

    // ── FRP Provisioning ──────────────────────────────────────────────
    'state.loading': 'Loading...',
    'state.loadFailed': 'Loading failed: {error}',
  },
};
