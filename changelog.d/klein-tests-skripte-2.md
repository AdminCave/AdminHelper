### Changed

- **Tests: der E2E-Teardown beendet nur eigene Prozesse:** `e2e_teardown` beendete per `pkill -f` jeden tauri-driver
  und jede Desktop-App des Nutzers, auch die einer anderen Sitzung oder eines parallelen Laufs. Jetzt markiert jeder
  Lauf seine Prozesse (`AH_E2E_RUN`) und der Teardown beendet nur diese, auch verwaiste nach einem hart beendeten
  wdio (R-2380).
