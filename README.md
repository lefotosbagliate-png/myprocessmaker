# MyProcessMaker

**English** · [Italiano](README.it.md)

Office process management in Python: you draw a procedure, prepare the forms people fill in, and the program takes each request to the right person until it is concluded. It is designed for offices and public bodies, with an interface in English and Italian.

It runs on **Windows and Linux** in a `venv`, without Docker, with SQLite or PostgreSQL.

![The Dashboard, with the tasks waiting and the charts](docs/immagini/cruscotto.png)

The screenshots show the English interface. The sample procedures and data that come with the test environment are in Italian.

## What it does

- **Dashboard:** your tasks first, then quick links that depend on your role and clickable charts, including requests by status and by procedure.
- **Process editor:** BPMN diagrams with lanes, tasks and gateways. Changes stay in a draft until you publish them.
- **Form editor:** text, dates, amounts, choices, tables with rows, calculated fields, lists and multiple attachments.
- **Where it stands:** every request shows the process diagram, with the steps done and the point where it is now.
- **Documents:** mail merge with the request data, as PDF and Word, also starting from an HTML file.
- **Email:** automatic notices, with any SMTP server.
- **Tables:** requests and tasks you can filter and export to Excel.
- **Administration:** roles, lists and the history of every step. The administrator can reassign a task, correct the data entered, change the attachments and send a request back.
- **Control panel:** a separate program that shows whether everything works, starts and stops the program, makes and restores backups, installs new versions and manages the certificate. It can also be used from another computer on the network.
- **Languages:** English and Italian, chosen by each person, with a text editor and language files to import and export. Dates, numbers, currency and units of measurement follow the language.
- **Network use:** HTTPS included, plus backups and updates that check that no data is lost.

### Where a request stands

![The process diagram, with the steps done in green and the current point](docs/immagini/disegno.png)

### Designing processes and forms

![The process editor](docs/immagini/editor_disegno.png)

![The form editor](docs/immagini/editor_moduli.png)

### Tables to export to Excel

![Purchase requests in a table](docs/immagini/tabelle.png)

### Language editor

![The program's texts, with their translation](docs/immagini/lingue.png)

### Control panel

![The panel, with the live and the test environment](docs/immagini/pannello.png)

## Trying it

You need Python 3.10 or later and, on the first start, the internet.

1. Download the program from [Releases](https://github.com/lefotosbagliate-png/myprocessmaker/releases), or from «Code», «Download ZIP», and extract it.
2. Run `prova.bat` on Windows or `./prova.sh` on Linux.
3. The browser opens at <http://127.0.0.1:8000/>, with four ready-made procedures and made-up users and requests.
4. The program starts in Italian: open the «Italiano» menu at the top right and choose «English».

To work with real data use `avvia.bat` or `./avvia.sh`, which starts from an empty archive. The test users and their password exist only in the test environment.

The control panel opens with `pannello.bat` or `./pannello.sh`. That is also where you make English the default language. The ports are changed with `porte.bat` or `./porte.sh`: at first they are 8000 for the program and 8008 for the panel.

To update a version already installed, choose the new zip in the control panel, under «Update». From versions before 1.11.0, drag it onto `aggiorna.bat` instead, or use `./aggiorna.sh` on Linux. Before touching the data the program makes a backup, then checks that nothing is missing.

The full guide is in [GUIDE.md](GUIDE.md): network use, backups, email, updates and process design. In the program, open it from «Help».

## Project status

The current version is 1.13.0. The news of each version is in [CHANGELOG.md](CHANGELOG.md). The automated tests pass on Linux, with SQLite and PostgreSQL. They have not been run on Windows yet.

## Development

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py test
```

It is based on Django and SpiffWorkflow. The code and its comments are in Italian; its structure is described at the end of [GUIDE.md](GUIDE.md).

## Licence

[GNU AGPL v3](LICENSE.txt). Anyone offering a modified version over a network must make its source code available.

The included components have their own licences, next to their files: [bpmn-js](https://github.com/bpmn-io/bpmn-js), whose bpmn.io logo must stay visible, [TipTap](https://tiptap.dev) and the Liberation fonts.

The project is inspired by [ProcessMaker](https://github.com/ProcessMaker/processmaker), but it is written from scratch and is not affiliated with the ProcessMaker company.
