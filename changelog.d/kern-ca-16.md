### Changed

- **Zertifikate: Erneuerung nur mit Besitznachweis:** Der ca-issuer erneuert ein Zertifikat nur noch, wenn der
  Client die neue CSR mit dem Schluessel des bisherigen Zertifikats signiert (`proof` an `/ca/renew`); ohne
  Nachweis antwortet er mit 403 und schreibt CN und Scope ins Log. Agent und Desktop-Client aelter als 0.48.0
  erneuern damit nicht mehr: vor dem Ablauf ihres Zertifikats auf 0.48.0 oder neuer heben, sonst hilft nur ein neues
  Enrollment.
