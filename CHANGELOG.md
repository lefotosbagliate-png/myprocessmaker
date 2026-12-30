# Changelog

Italiano: [CHANGELOG.it.md](CHANGELOG.it.md)

## 1.20.0 (30 December 2026)

- New «Reports» page: PDF prints with filters and preview. For everyone there are the dossier of a request, the list of requests, the tasks of a person and a summary with charts. Everyone prints only the requests they can already open.
- Administrators also get procedure times, stalled tasks, workload, the sheet of a procedure, the register of interventions and the list of people and groups.
- The dossier can merge into a single PDF the data, the images, the history, the diagram with the point reached, the documents created and the PDF attachments. It can also be opened from the request's page, with «Print the dossier».
- In «Tables» there is «Export to PDF», with the fields, filters and order chosen on the page.

## 1.19.0 (30 December 2026)

- A task can also be assigned to another group or to a specific user, instead of the lane's role. You choose it in Design, «Forms», in the «Who does it» section, among all the groups and all the active users.
- In the diagram, below each task that does not go to the lane's role, you can read who it goes to: both in Design and in the requests.
- If the chosen user is no longer active, or if there is no active person in the group, the task appears to administrators among those to assign. This also applies to lane roles left without people.
- Groups and users can be renamed without changing the process. Those a published process assigns a task to cannot be deleted.
- When importing a process, groups and users are looked up by name. Those missing are reported and must be chosen before publishing.

## 1.18.1 (30 December 2026)

- Fields added to or changed in a form also appear in requests already started, in all the steps not yet completed. This applies right after publishing, even to tasks already open.
- Completed steps stay as they were, with their data. If the request is sent back, the step to redo uses the new form; in the history the previous one can still be read as it was.
- A removed field stays in the requests in progress only if it is still needed by a gateway, a formula or an email of that request, or if it already holds a value.
- If the form changes while someone is filling it in, a message says so when they send it, and what they wrote stays on the page.

## 1.18.0 (30 December 2026)

- Forms have the «Image» field: whoever fills it in uploads their own image, for example an identity document, and sees it straight away, reduced to fit the form. A click opens it at full size.
- The image belongs to the request: it appears on its page, in the history and in the following steps. Only those who can already read that request can open it.
- The field is added in Design, «Forms». Like the other fields, it appears in the requests started after publishing.
- Attachments can now also be GIF and WebP files.

## 1.17.1 (30 December 2026)

- Variables and «Who does it» also apply to requests already started, from the next task that opens after publishing. Before, a request in progress went on assigning tasks as it did when it started.
- If the step that sets a variable had already been completed, the value is worked out from what the request has recorded, for example who filled it in.
- Tasks already open stay with whoever has them. To change them use «Reassign», or take the request back to the earlier step.

## 1.17.0 (30 December 2026)

- Every form can store variables, which take their value on their own when it is submitted: a fixed value, a field already filled in, the person who filled it in with id, first name, last name and email, the date and time. They are defined in Design, «Forms», in the task settings.
- A task can be assigned to the person stored in a variable, for example to give it back to whoever carried out an earlier step. The person is recognised by their id: a change of name makes no difference.
- If the variable is empty or the user is no longer active, the task goes to the administrator, who finds it on the Dashboard, under «To assign», with the reason.
- Variables can be used in gateways, documents, emails, calculated fields and Tables. They apply to requests started after the process is published.
- The «To assign» tasks also include those given to a person who has since been deactivated.

## 1.16.0 (29 December 2026)

- The test environment can also be opened from PCs on the network: it follows the same choices as the live environment for who can open it, names and certificate, even if you start it with prova.bat. The data stays separate and the top of every page says «Test environment».
- Warning: if the program is already open to the network, after the update so is the test environment when you start it. Anyone can sign in, because the password is shown on the sign-in page: do not put real data in it.
- The control panel tries to open the program and the panel from every network address and tells you what does not answer.
- Fixed: the program refused a server address that was not written among the names, for example with several network cards or after an address change. It now accepts all the computer's own addresses; for an unknown name it explains what to do.

## 1.15.0 (29 December 2026)

- The program and the control panel are used without a certificate, even on the network: the address starts with http:// and the browser shows no warnings. Passwords and data, however, cross the office network unencrypted.
- In the control panel, in «Encryption and certificate», you switch to the encrypted connection and back. The first time you choose from the server, then also from the panel used from another PC.
- Anyone already using the encrypted connection stays encrypted after the update, until they choose otherwise.
- When the mode changes, anyone opening the previous address is taken to the new one and may have to sign in again. The panel password never crosses the network unencrypted, even without a certificate.

## 1.14.0 (29 December 2026)

- From the control panel you decide who can open the program, only the server or the whole network, without editing impostazioni.ini by hand. The panel suggests the server's name and address, creates the certificate, restarts and shows the address to give your colleagues.
- If the program does not start again with the new choices, the panel puts the previous ones back and restarts it.
- The «Use from other computers» card, which concerns only the panel, is now called «Use this panel from another PC».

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
