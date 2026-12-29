# Changelog

Italiano: [CHANGELOG.it.md](CHANGELOG.it.md)

## 1.13.0 (29 December 2026)

- «To do» is now called Dashboard and is richer: pie charts of requests by status and by procedure, and the requests started in the last 6 months. Choosing a slice or a column opens the matching list.
- «Quick links» lead to the most used actions, depending on your role. Whoever sees all the requests also finds those waiting for more than 7 days.
- Administration has the same look and the same menu as the rest of the program. What it does has not changed.
- The theme is always light, even if the computer is set to the dark one.

## 1.12.1 (29 December 2026)

- Fixed: if English was chosen as the default language before the first start, the test environment was left without the sample requests. If they are missing, they are added on the next start.

## 1.12.0 (29 December 2026)

- The program is in Italian and English. Everyone chooses their own language from the menu at the top; the default one is set in the control panel, and at first it is Italian.
- The texts you wrote are not translated: names of procedures, fields, documents, emails and data stay as they are.
- In Administration, «Languages», the administrator changes the texts, adds languages, and imports and exports language files.
- Dates, numbers, currency and units of measurement follow the reader's language. Only the way they are written changes: no value is converted.
- In Design, number fields can have a unit of measurement, for example days or km.

## 1.11.0 (29 December 2026)

- A new version is installed from the control panel: choose the zip, read what changes and confirm. The panel stops the program, updates it with the same checks as aggiorna.bat and restarts what was running.
- From the panel you can also go back to the previous version, with the data of that time. Before confirming you see what will be lost; the current data stays in a backup.
- From another computer on the network, installing a version or going back needs the panel password again.
- aggiorna.bat and aggiorna.sh stay, and are still needed to move to this version.

## 1.10.1 (29 December 2026)

- Fixed: a document added or changed and then published was not created in requests already started. Now it applies to them too, from the next step.
- If the step had already been completed, the administrator finds the document under «Missing documents», on the request page, and creates it with «Create now».
- The editor shows «Draft saved, not yet published», as a reminder that changes apply only after «Publish».

## 1.10.0 (29 December 2026)

- The administrator reassigns a task directly from the request page, with the «Reassign» button. The rules are the same as in Administration, «Tasks».
- Next to the task in progress you also see who assigned it.

## 1.9.0 (29 December 2026)

- Every request's page has the process diagram, with the steps done, the path followed and the point where it is now.
- The same diagram opens from the page of the task you are doing.
- It also applies to requests already in progress or concluded: you see the diagram they started with, not the one published later.

## 1.8.0 (29 December 2026)

- The control panel manages the encryption certificate: expiry, new certificate, organisation certificate, file for the PCs.
- Working ports are changed with porte.bat or porte.sh: those of the program, the panel and the test environment.
- Warning: the panel's initial port changes from 8001 to 8008. Change the address saved on other computers and any firewall rule.

## 1.7.0 (29 December 2026)

- The control panel can also be used from another computer on the network, with its own password and an encrypted connection.
- Network use is turned on from the server, in the «Use from other computers» box: until you choose the password it stays off.
- After five wrong passwords the panel blocks that computer for a while, and it records every sign-in.

## 1.6.0 (29 December 2026)

- Separate control panel: run pannello.bat or pannello.sh. It works even if the program is stopped.
- It shows whether libraries, archive, attachments, certificate and backups are all right, for the live environment and the test one.
- It starts, stops and restarts each of the two environments, makes backups and restores them.

## 1.5.0 (29 December 2026)

- For each form you choose between normal width and full screen, in Design, «Forms».

## 1.4.0 (29 December 2026)

- The administrator can add and remove attachments in every completed step, even where the form has none.
- Removed files are no longer seen, but the administrator can put them back.

## 1.3.0 (29 December 2026)

- The administrator can send a request back to an earlier step, even if it is concluded: the process restarts from there.
- The administrator can correct at any time the data entered by anyone in completed steps.
- The history shows who intervened, when, the reason and the values before and after.

## 1.2.0 (29 December 2026)

- Whoever opens a task finds at the top all the documents generated in the earlier steps, also for requests already in progress.
- «View» opens the document over the page, without losing the data being entered.

## 1.1.0 (29 December 2026)

- Mail-merge documents are created in Word too: in the request, next to «Download PDF», there is «Download Word».
- The Word file can also be downloaded from the editor's preview.
- Documents already created stay in PDF only, and emails still attach the PDF.

## 1.0.1 (28 December 2026)

- The test users' password has changed: it is shown on the sign-in page of prova.bat. Real users do not change.

## 1.0.0 (28 December 2026)

- First numbered version: the number is shown at the bottom of every page and in backups.
- Online help, with a guide for each page and a search.
- Guided update with aggiorna.bat. Before updating the data the program always makes a backup, and then checks that nothing is missing.
- New fields in forms: calculated field, list from a stored list and multiple attachments.
