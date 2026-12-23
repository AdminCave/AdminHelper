### Fixed

- **Monitoring:** Der Wechsel eines bestehenden Problems auf eine andere Stufe (etwa von `warning` auf `critical`
  oder auf `unknown`) ist jetzt wie das erste Problem mit `consecutive_fails` gedaempft; die Meldung traegt bis
  dahin "(failure n/m)". Ein Check, der zwischen zwei Stufen pendelt, geht nach 2 x `consecutive_fails`
  Fehl-Messungen in Folge auf die schlimmere (R-2013).
