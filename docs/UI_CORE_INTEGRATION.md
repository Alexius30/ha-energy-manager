# Gemeinsame Oberfläche

Der Entwicklungsstand benötigt UI Core mit application.mjs und energy.mjs.
UI Core zuerst installieren und die Oberfläche neu laden. Ältere Installationen
zeigen einen Hinweis. Das Backend bleibt unabhängig. Keine lokale UI-Kopie.

Die Integration liefert die Navigation über routes.mjs, Messwerte, Geräteerkennung
und den authentifizierten Datenzugriff. UI Core verwaltet das Shadow DOM, die
gemeinsame Navigation, Kennzahlen, Diagramme, Formulare und Interaktionen.
Fachspezifische Ansichten enthalten noch eigene Beschriftungen im UI Core.

Für lokale Tests UI Core unter .ui-core-contract bereitstellen. Danach
node --test tests/frontend/*.test.mjs und mit UI_CORE_CHECKOUT=.ui-core-contract
die beiden Python-Browsertests unter tests/frontend ausführen.
Vor Freigabe den Testbranch auf den geprüften UI-Core-Commit festlegen.
