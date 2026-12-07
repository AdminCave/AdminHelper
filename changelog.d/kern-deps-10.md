### Security

- **Desktop-E2E-Abhaengigkeiten:** die WebdriverIO-Kette in `apps/desktop/e2e` auf 10.2.0 gehoben und `glob` sowie
  `minimatch` per `overrides` auf behobene Versionen gesetzt; `npm audit` meldet dort keine Vulnerability mehr
  (vorher 14 moderate und eine hohe in `ws`). Betrifft nur die Testumgebung, nicht die ausgelieferte App.
