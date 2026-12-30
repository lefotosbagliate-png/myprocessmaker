# MyProcessMaker guide

Guida in italiano: [LEGGIMI.md](LEGGIMI.md)

Office process management in Python, inspired by [ProcessMaker](https://github.com/ProcessMaker/processmaker).
It runs on Windows and Linux in a `venv`, without Docker. It needs Python 3.10 or later and, on the first start, the internet.

If this is your first time, follow the steps in [README.md](README.md#getting-started). The user guide is inside the program: press **Help**, at the top right. The version number is at the bottom of every page.

The program starts in Italian. To switch to English, open the menu at the top right that says «Italiano» and choose «English». This guide uses the English names. The `.bat` and `.sh` files, the settings file and the sample procedures are in Italian, so their names are quoted as they are.

## Trying it

Run `prova.bat` (Windows) or `./prova.sh` (Linux). The browser opens at <http://127.0.0.1:8000/>.
The people are made up, the password is `Password123!` for everyone, and the data is kept in the `dati-prova` folder.

| User | Role | Meaning |
| --- | --- | --- |
| richiedente | Richiedente | Requester |
| ragioneria | Ragioneria | Accounting |
| responsabile | Responsabile | Manager |
| seconda_firma | Seconda firma | Second signature |
| ufficio_acquisti | Ufficio acquisti | Purchasing office |
| ufficio_personale | Ufficio personale | Personnel office |
| redattore | Redattore | Author |
| revisore | Revisore | Reviewer |
| validatore | Validatore | Validator |
| protocollo | Protocollo | Records office |
| progettazione_dei_processi | Progettazione dei processi | Process design |
| admin | Administration | Administrator |

Every role has its own user, including the roles you add in your processes: the user is created when `prova.bat` is restarted. People already there stay as they are. These users do not exist with `avvia.bat`, where the real data is: there, people are created in **Administration**.

On the first start you also find 14 made-up requests, at different points of their path: 3 for leave, 4 for expenses, 5 for stationery purchases and 2 documents to validate. They were started by three made-up employees (`giulia.marchetti`, `marco.fontana`, `sara.bellini`, same password) and by the author. They are added only once and send no emails.

Four processes are ready to use, and you can change or deactivate them. This is who they go through:

- **Richiesta di acquisto** (purchase request): richiedente, ragioneria, responsabile, seconda_firma (only above the threshold), ufficio_acquisti, then richiedente again.
- **Richiesta di ferie** (leave request): richiedente, ufficio_personale, responsabile, ufficio_personale.
- **Rimborso spese** (expense claim): richiedente, ragioneria, responsabile, ragioneria.
- **Validazione di un documento** (document validation): redattore, revisore, validatore, protocollo.

## Reading the Dashboard

At the top you see the numbers, then your tasks with the quick links, and below them the charts: requests by status, by procedure and by month, how long the tasks have been waiting and where the requests in progress stand. Click a slice, a column or a name to open the list.
Yellow means a wait of 4 days or more, red over 7. Everyone sees only their own tasks and the requests they can read.

## Using it

Start it from the control panel, or run `avvia.bat` or `./avvia.sh`. The administrator is created before the first start: in the panel, or in the window that asks for name and password. The data is kept in the `dati` folder.
This environment starts empty: no requests, no users besides the administrator and no procedures. To bring in a procedure you have tried, open `prova.bat` and in **Design** press «Export»; then run `avvia.bat` and in **Design** use «Import a process» and publish it. The supplied procedures can also be imported directly: select together the `.bpmn` and `.json` files with the same name in `processi/definizioni`. The roles it uses are created automatically: assign them to people in **Administration**.

From **Administration**:

- **Users:** create the people and assign their roles, which are called groups here.
- **Processes:** set the second signature threshold, or deactivate a process.
- **Tasks:** pass an open task to someone else, for example when a person is away. They can do it even without having the role, but the combinations excluded by the process stay forbidden, such as approving your own request. To override them tick «Force the assignment»: the history shows who did it and which rule was overridden.

Only the administrator also sees **Reassign** on the request page, next to each task still to be done. It does the same thing.

The page of each request, and that of the task you are doing, show the process diagram with the steps done, the path followed and the point where the request is now. It is the diagram the request started with, even if the process has changed since.

On a request's page, under each step of the history, the administrator finds three buttons, even if the request is concluded or cancelled:

- **Correct the data:** changes the data entered in that step, by anyone, without moving the request. It updates the calculated fields and, if you like, creates the documents again. The choices already made by the process do not change: if it would have made a different one, a notice says so.
- **Attachments:** adds and removes files, even where the form has none. A removed file can no longer be downloaded, but it stays in the archive: the administrator can put it back.
- **Send back here:** the step becomes due again, with the earlier data already filled in, and the process restarts from there.

Nothing is deleted: the history shows who intervened, when, the reason and the values before and after.

## Control panel

Run `pannello.bat` or `./pannello.sh`. It is a separate program and works even if MyProcessMaker is stopped or does not start. For both the live and the test environment it:

- checks libraries, archive, attachments, emails, certificate and backups;
- starts, stops and restarts, including what was opened with `avvia.bat` or `prova.bat`;
- opens the program to the network, or to the server only: see «Using it on a network»;
- makes backups and restores them, after a confirmation and setting the current data aside;
- installs a new version of the program and goes back to the previous one: see «Updating it».

To use it from another PC on the network:

1. On the server, in the «Use this panel from another PC» box, choose a password of at least 10 characters and press «Turn on». It is separate from the MyProcessMaker ones. Without a password the panel can be reached only from the server.
2. Allow Python to receive connections from the private or domain network, if Windows asks. If it does not ask and the panel does not open, type this in a Command Prompt opened as administrator:
   `netsh advfirewall firewall add rule name="Pannello MyProcessMaker" dir=in action=allow protocol=TCP localport=8008 profile=domain,private`
3. On the other PC open the address shown in the box, for example `http://office-server:8008/`.

The panel follows the same encryption choice as the program: see «Using it on a network». Its password never crosses the network unencrypted, even without a certificate. After five wrong passwords that PC is blocked for a minute, then for longer and longer. Sign-ins and errors are in `dati/pannello/accessi.log`. If you forget the password, choose another one from the server. Do not open this port to the internet.

The panel window must stay open on the server. Closing it does not stop MyProcessMaker. The messages are kept in `pannello.log` and `avvio.log`, in the data folder.

**Encryption certificate.** In the panel you see the one in use and when it expires, create a new one, upload your organisation's (`.pfx`, or `.crt`, `.cer` or `.pem` with its key) and download the file to install on the PCs. The panel uses it at once, the program after a restart. Uploaded certificates are kept in `dati/certificati`, not in the backups: keep the original file.

## Languages

The program is in Italian and English. Everyone chooses their own language from the menu at the top. The default language, Italian at first, is set in the control panel or in `impostazioni.ini` (`[lingua]`, `predefinita`: write `en` for English) and applies to the sign-in page, documents and emails.

In **Administration**, «Languages», the administrator changes the texts, adds other languages, imports and exports language files, and sets dates, numbers, currency and units of measurement. Only the way they are written changes: no value is converted. The changes are kept in `dati/lingue`, are included in backups and stay after an update.

The texts you write, such as names of procedures, fields, documents and emails, are not translated. The `.bat` and `.sh` files, `impostazioni.ini` and the names of the supplied roles stay in Italian.

## Working ports

At first the program and the test environment use port 8000, the control panel 8008. To change them run `porte.bat` or `./porte.sh`, or write everything in one command: `porte.bat 8000 8008` (a third number changes the test environment). The script saves the values in `impostazioni.ini` without touching the rest. It refuses ports in use, those browsers do not open, and the same port for program and panel.

The new ports apply after restarting the program and reopening the panel. If the firewall has rules by port number, they must be updated: the script prints the command. Tell your colleagues: saved addresses and those in emails already sent have the old port.

Up to 1.7.0 the panel's initial port was 8001.

## Tables and Excel

The **Tables** page lists in a single table all the requests of a process, or its tasks, even of a single step.

- **Fields to show:** choose among the general data and the fields of each form. The program remembers the last choice made for each list.
- **Filters and order:** filter by status, period and text; to sort, click the name of a column.
- **Export to Excel:** downloads an `.xlsx` file with all the rows found, the same fields and the same order. Dates and amounts are real values, ready for sums and filters.
- **Export to PDF:** the same table, ready to print.

Everyone sees and exports only the requests they can already read; the administrator sees them all. Tables filled in inside forms take up one cell, with one line of text per entry; their totals are separate fields.

## Reports and prints

The **Reports** page prepares PDF prints, with filters and a preview.

- **For everyone:** the dossier of a request (data, images, history, the diagram with the point reached and, at the end, the documents created and the PDF attachments), the list of requests, the tasks of a person, and a summary with charts.
- **For administrators:** procedure times, stalled tasks, workload, the sheet of a procedure, the register of interventions, and people and groups.

Everyone prints only what they can already read. Every sheet shows the filters used, who printed it and when.

## Using it on a network

1. On the server run `pannello.bat` or `./pannello.sh`. In «Open the program to colleagues» choose «The whole office network»: the server's name and address are already filled in. Press «Save».
2. The panel restarts the program and shows the address to give your colleagues, for example `http://office-server:8000/`.
3. If Windows asks, allow Python to receive connections from the private or domain network, not from the public one. If it does not ask and the PCs cannot open it, use the firewall command at the bottom of the box.

The panel tests every address by itself and writes which ones answer. Always type the whole address, with `http://` and the port.

The choice also applies to the test environment, even if you start it with `prova.bat`: same names and same certificate, data always separate. The top of every page says «Test environment». Anyone on the network can enter it, because the password is on the sign-in page: do not put real data in it.

It can also be done by hand: in `impostazioni.ini`, section `[server]`, write `indirizzo = 0.0.0.0` and, in `nomi`, the names or addresses of the server, then restart. If the file does not exist, copy `impostazioni.esempio.ini`.

**Encryption.** At first the program and the panel are used without a certificate: the browser shows no warnings, but passwords and data cross the network unencrypted. To encrypt, in the panel go to «Encryption and certificate» and choose «With certificate». The first time this is done from the panel opened on the server, then also from another PC. The addresses then start with `https://`; anyone opening the previous address is taken to the new one. By hand it is `https = yes` or `https = no` in `[server]`. Installations that already used a certificate stay encrypted after an update.

**Certificate.** If your organisation has one for the server, upload it in the panel: it is the best choice, because browsers recognise it right away. Otherwise the program creates one, `dati/https/certificato.crt`, which lasts five years. Until you install it on your colleagues' computers the browser shows a warning. To install it on Windows open the file, choose «Install Certificate», «Local Machine» and the store «Trusted Root Certification Authorities»; whoever manages the domain can distribute it to everyone with group policies. Never copy `chiave.pem`. If you change the names, the program creates a new certificate, to be installed again.

The program folder contains data and keys: on the server, let only those who manage it open it.
For PostgreSQL see the `[database]` section of the same file.

## Backups

- **Backup:** `backup.bat` or `./backup.sh`, even while the program is in use. It creates a zip in the `backup` folder, or in the one named in `impostazioni.ini`, with archive, attachments, documents, settings and keys. Keep it in a protected place, preferably on another computer.
- **Every night, on Windows:** in the Task Scheduler create a task that runs `backup.bat` with the argument `auto`. Old backups are never deleted: now and then remove those you do not need.
- **Restore:** stop the program and run `ripristina.bat` or `./ripristina.sh`, then choose the backup from the list. You can also drag a zip onto the `ripristina.bat` icon. The current data is not lost: it goes into `dati/prima-del-ripristino-...`.
- **On another computer:** extract the program, run `ripristina.bat` with the backup and then `avvia.bat`. This is also how to move from SQLite to PostgreSQL.
- **Test data:** `backup.bat prova` and `ripristina.bat prova`.

After a restore everyone has to sign in again. Emails that were about to go out are not repeated by themselves: you find them in the **Emails** log.

## Email

The administrator adds the mailboxes in **Administration**, **Email accounts**. Any SMTP server works, including internal ones: port, encryption and username can be chosen; for a server with its own certificate tick «Trust this server's certificate». The IMAP server is optional and is only used to save a copy in the sent mail. «Send a test email to» checks that everything works.

People receive emails at the address in their details, in **Users**. The **Emails** log shows what went out and why something did not; from there you can send it again. If the server does not answer, the program retries by itself four times in about two and a half hours. Passwords are encrypted with the key in `dati/chiave-segreta.txt`: keep it with the backups and do not give it to anyone. For the links in emails to open from other computers, set `nomi` or `collegamento` in `impostazioni.ini`.

## Updating it

**From the control panel:** under «Update» choose the zip, read what changes and confirm. The panel stops the program, updates it, restarts what was running and reopens by itself. From another PC it asks for the password again. Use only zips received from whoever distributes the program: installing one means running what it contains on the server.

**Without the panel, or from a version before 1.11.0:**

1. Stop the program and close the panel.
2. Drag the zip of the new version onto the `aggiorna.bat` icon, in the folder that contains your data. On Linux: `./aggiorna.sh new.zip`.
3. When it says the version is installed, start the program as usual.

**Only from a version without a number**, which does not have `aggiorna.bat` yet, extract the zip over the existing folder and start the program. The data is updated anyway, with the same checks.

The program protects the data at every update, test data included:

- first it makes a backup in the `backup` folder; if it cannot, it updates nothing;
- it updates a duplicate (with PostgreSQL, a single transaction) and compares every row and every attachment with the earlier ones. The updated data replaces the old data only if nothing is missing;
- if a step fails, it restores the previous version with its data;
- it does not open data already used with a newer version.

The files of the replaced version stay in `versioni-precedenti`. To go back use «Go back to version…» in the panel, which also restores the data of that time and keeps a copy of the current data. Without the panel, stop the program, type `aggiorna.bat indietro` in the Command Prompt, then run `ripristina.bat` and choose the backup made before the update.

## Designing processes and forms

Processes are created and changed in **Design**. The administrator and the people in the group «Progettazione dei processi» can see it.

- **Diagram:** lanes are the roles, rectangles the tasks, diamonds the gateways. Select an element to see its properties on the right.
- **Forms:** fields, texts and button of each task, and who can do it. Fields are added by clicking or dragging. Each task can also correct the data entered in the earlier ones, if you choose it in its settings.
- **Form width:** in the settings of each task, normal or full screen, with the data already entered and the history below the form.
- **Units of measurement:** a number field can have a unit, such as days or km, shown in the reader's language.
- **Tables in forms:** the «Table with rows» field has the columns you choose, and people add the rows they need, up to 200. Column totals can be used in conditions and documents.
- **Calculated field:** worked out from other fields and updated while the form is filled in; people cannot change it. The formula uses the field names, chosen from a menu, with `+ - * /` and brackets: `quantity * price`, `net * 22%`, `to - from + 1` for days, `delivery + 7` for a date, `name + " " + surname` for text. It can use the data of earlier tasks, table totals and adjustable values. In a table column it uses the other columns of the same row. Empty numbers count as zero; if a date is missing the result stays empty.
- **List from a stored list:** people choose a value from a list, such as suppliers or offices. Only the administrator creates and changes the lists, in Administration, «Lists», one value per line. Changes apply immediately in every form, without publishing the processes again, and do not touch the values already chosen. The same list serves several forms; it can be deleted only if nobody uses it.
- **Multiple attachments:** several files in the same field, also chosen in several goes: up to 20, each 10 MB at most, and 50 MB in the whole form.
- **Image:** a picture uploaded by whoever fills in the form, such as an identity document. It is shown resized inside the form; a click opens it at its real size. Only people who can read the request can open it.
- **Variables:** data stored on its own when a form is submitted: a fixed value, a field, who filled it in (person, id, username, first name, last name, email), the date and time. They can then be used in gateways, documents, emails, calculated fields and Tables.
- **Task assigned to a variable:** in «Who does it» choose «The person in a variable», to give a step back to whoever carried out an earlier one. If the variable is empty or the user is no longer active, the task goes to the administrator, who finds it on the Dashboard under «To assign». The same happens if a rule of the task excludes that person, for example «Whoever started the request cannot do it».
- **Task assigned to another group or to a user:** in «Who does it» you can also choose any group or any active user instead of the lane's role. If the user is no longer active, or nobody active is in the group, the administrator finds the task under «To assign».
- **Documents:** mail-merge texts, with fixed parts and data taken from the request. For each one you choose after which task to create it. The document opens from the request page and from that of every following task, together with all those generated earlier. It is downloaded as PDF or Word and does not change any more, even if the data is corrected. «New from HTML» and «HTML» import a file or some code; you can also paste from Word or from a web page. In the file, fields are written `{{oggetto}}` or `{{Importo stimato}}`. Text, headings, lists, tables and included images are kept, colours are not.
- **Email:** notices that go out when a task is due or completed, or when the request concludes or is cancelled. For each one you choose who sends it, to whom, the text, fixed or with the request data, and the PDFs to attach.
- **Exporting and importing:** «Export» downloads the diagram, forms, documents, emails, images and lists used in a single zip. «Import a process» accepts that zip or a BPMN file, from another program too, on its own or with its forms file. The result is a draft, to check and publish. The BPMN and the forms can also be downloaded and uploaded separately, in «File and versions».
- **Adjustable values:** values such as a spending threshold, later changed in the administration.
- **File and versions:** downloads or uploads the BPMN and takes up an earlier version again.

Changes are saved by themselves in a draft. **Publish** checks them and activates them for new requests; those already started keep their original diagram and emails. For them the forms of the steps not completed yet, the documents to create, the form width, the variables and who does the next tasks change; tasks already open stay with whoever has them.
**Delete draft**, in Design, removes a draft after a confirmation: the published process stays as it is.

## For developers

The code, its comments and its names are in Italian.

- `processi/progettazione.py` and `processi/static/processi/editor/` contain the editors.
- `processi/motore.py` connects SpiffWorkflow to the database; `processi/definizione.py` checks uploaded files.
- `processi/percorso.py` works out from the engine the point where a request is; `static/processi/percorso.js` shows it on the diagram.
- `processi/formule.py` works out calculated fields; `static/processi/calcoli.js` does the same while the form is filled in.
- `processi/variabili.py` works out the form variables; the same entries are in `static/processi/editor/variabili.js`.
- `processi/stampa.py` creates the PDFs and `processi/word.py` the Word files; the PDF fonts are in `processi/caratteri/`.
- `processi/posta.py` prepares and sends emails.
- `processi/destinatari.py` handles the groups and users a process assigns a task to; `processi/unione.py` updates the forms of requests already started after a process is published.
- `processi/prospetti.py` prepares the tables and the Excel files.
- `processi/report.py` has the catalogue of prints, with the filters and data of each; `processi/foglio.py` takes care of their look, the charts and the BPMN drawing.
- `processi/versione.py` has the version number, `processi/novita.py` the news and `processi/templates/processi/aiuto/` the help texts: update them for every version.
- `aggiorna.py` replaces the program files; `processi/aggiornamento.py` updates the data and compares it with the earlier data. If a version changes values already entered on purpose, declare it in `CAMBIATI_APPOSTA`.
- `pannello.py` and `pannello.html` are the control panel, which uses only the Python standard library; `processi/in_funzione.py` is how it recognises and stops the running program, and `manage.py stato` checks an environment. After an update the panel reopens with `--riaperto` and reads how to continue from `dati/pannello/ripresa.json`: if you change that format, think of the previous version's panel.
- `processi/lingue.py` looks up the texts and formats of each language; `processi/caricatore.py` translates the pages before compiling them. In the code, texts are written in Italian inside `t("…")`. After changing one, run `manage.py testi`, which updates `processi/traduzioni/testi.json`, and translate it in `processi/traduzioni/en.json`: the automated tests check that nothing is missing.
- `porte.py` changes the ports; `processi/impostazioni.py` writes to `impostazioni.ini` without losing comments and values; `processi/certificati.py` describes and checks certificates.
- `processi/https.py` is the web server with the certificate; `processi/backup.py` makes backups and restores; `processi/scambio.py` exports and imports.
- `processi/definizioni/` and `processi/esempi.py` contain the procedures and requests of the test environment.
- Tests: `.venv/bin/python manage.py test` (on Windows `.venv\Scripts\python manage.py test`).
- Release steps: [strumenti/RELEASING.md](strumenti/RELEASING.md).

Licence: AGPL v3 (`LICENSE.txt`). The diagram editor and the diagram in requests use [bpmn-js](https://github.com/bpmn-io/bpmn-js), under its own licence in `processi/static/processi/vendor/bpmn-js/LICENSE`: the bpmn.io logo in the corner of the diagram must stay visible. The document editor uses [TipTap](https://tiptap.dev) (MIT) and the PDFs the Liberation fonts (OFL): their licences are next to the files.
