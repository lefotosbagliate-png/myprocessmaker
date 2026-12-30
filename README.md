# MyProcessMaker

**English** · [Italiano](README.it.md)

Office process management in Python: you draw a procedure, prepare the forms people fill in, and the program takes each request to the right person until it is concluded. It is designed for offices and public bodies, with an interface in English and Italian.

It runs on **Windows and Linux** in a `venv`, without Docker, with SQLite or PostgreSQL.

![The Dashboard, with the tasks waiting and the charts](docs/immagini/cruscotto.png)

**In a hurry?** Go to [Getting started](#getting-started). To set it up for your office, see [Using it with your own data](#using-it-with-your-own-data).

The screenshots show the English interface. The sample procedures and data that come with the test environment are in Italian.

## Getting started

The quickest way to see the program is the **test environment**: it comes with made-up people and requests, and it never touches real data. You need about five minutes.

### 1. Install Python

You need Python 3.10 or later, and the internet for the first start only.

- **Windows:** install Python from [python.org/downloads](https://www.python.org/downloads/). To check it, open the Command Prompt, type `py` and press Enter: when you see `>>>`, Python is ready. Close that window.
- **Linux:** Python is usually already there. On Debian and Ubuntu also run `sudo apt install python3-venv`.

### 2. Download the program

1. On this page press the green **Code** button, then **Download ZIP**.
2. Extract the zip into a folder of your own, for example `C:\MyProcessMaker`. On Windows right-click the zip and choose «Extract All»: do not start the program from inside the zip.

### 3. Start the test environment

1. Open the extracted folder and double-click **`prova.bat`** («prova» means test). On Linux type `./prova.sh` in a terminal.
2. Wait. The first time it downloads what it needs and can take a few minutes; the messages in the black window are in Italian. If Windows warns you about an unknown file, choose «More info», then «Run anyway».
3. The browser opens by itself at <http://127.0.0.1:8000/>. If it does not, open that address yourself.
4. For English, open the **Italiano** menu at the top right and choose **English**.

Keep the black window open while you use the program. To stop it press Ctrl+C there, or close the window.

![The sign-in page of the test environment, with the list of the test users](docs/immagini/accesso_prova.png)

### 4. Follow a request, from start to finish

The password is `Password123!` for everyone. The sample procedures are in Italian, so here is what to press:

| | Sign in as | What to do |
| --- | --- | --- |
| 1 | `sara.bellini` (an employee) | Under «Quick links» choose **Richiesta di acquisto** (purchase request). Fill in subject, reason, quantity and an amount such as `300`, then press **Complete**. |
| 2 | `ragioneria` (accounting) | Next to «Verifica la copertura» press **Take on**, choose **Presente** (the money is there), then **Complete**. |
| 3 | `responsabile` (manager) | Press **Take on**, choose **Approva** (approve), then **Complete**. |
| 4 | `admin` (administrator) | Open **Requests** and the new request: the diagram shows the steps done and where it is now. |

To change person press **Sign out** at the top right. As `admin` also have a look at **Design**, where processes and forms are drawn.

## Using it with your own data

The **live environment** is separate and starts empty. The simplest way to set it up is the control panel.

### 1. Open the control panel

Stop the test environment, then double-click **`pannello.bat`** (on Linux `./pannello.sh`). The panel opens in the browser. Keep its window open while you use it.

### 2. Make the first settings

1. **Language.** At the bottom of the «Programma» box, under «Lingua predefinita del programma», choose **English**. The panel changes at once, and new users will see the program in English.
2. **Libraries.** If you have not used the test environment before, press **Install the libraries** in the same box and wait for «Successful».
3. **Administrator.** In the «Live environment» box fill in «Create the administrator»: username and a password of at least 8 characters that is not a common one. Write it down: it is the first account, the one that creates all the others.
4. **Start.** Press **Start**, then **Open**, and sign in with that account.

![The live environment before the first start: create the administrator](docs/immagini/pannello_primo_avvio.png)

### 3. Prepare the program

Signed in as the administrator:

1. **Add a procedure.** In **Design** choose «Create process» to draw your own. To begin with a ready-made one, choose «Import a process» and select together the two files with the same name in the folder `processi/definizioni`, for example `richiesta_acquisto.bpmn` and `richiesta_acquisto.json`. Press «Import into a draft», then **Publish**.
2. **Create the people.** In **Administration**, «Users», press «Add», write username and password and press «Save and continue editing». Add name and email there.
3. **Give them their roles.** On the same page, under «Groups», move the roles of that person to the right, then save. The roles are those used in the procedures: without one, a person has nothing to do. Give the requester and the approver to two different people, because nobody can approve their own request.
4. **Email, if you want notices.** In **Administration**, «Email accounts», add the mailbox the program sends from.

### 4. Open it to your colleagues

At first only the computer it runs on can open the program.

1. In the control panel go to **Open the program to colleagues**, choose **The whole office network** and press **Save**. The name and address of the computer are already filled in.
2. The panel restarts the program, checks every address and shows the ones to give to your colleagues, for example `http://office-server:8000/`. They must type the whole address, with `http://` and the port.
3. If Windows asks, allow Python on private or domain networks, not on public ones.

![The box that opens the program to the network, with the addresses checked](docs/immagini/pannello_rete.png)

Two things to know:

- **Passwords and data are not encrypted at first.** For real use choose **With certificate** in «Encryption and certificate», in the same panel, and install the certificate on the PCs as explained there.
- **The same choice opens the test environment too.** Anyone on the network can enter it, because its password is on the sign-in page: never put real data in it.

### 5. Look after the data

In the control panel press **Make a backup now** from time to time, and keep a copy on another computer. New versions are installed from the same panel, under «Update»: the program makes a backup first and checks that nothing is missing. After switching the computer off, start the program again from the panel.

### If something does not work

| What you see | What to do |
| --- | --- |
| Python cannot be found | Install it from [python.org/downloads](https://www.python.org/downloads/), then start again. |
| The libraries are not installed | Check the internet connection. If the office uses a proxy, ask whoever manages the network. |
| Port 8000 is already in use | Something else is using it, perhaps the other environment. Stop it, or change the port with `porte.bat` or `./porte.sh`. |
| «Permission denied» on Linux | Run `chmod +x *.sh` in the program folder. |
| It opens on the server but not from another PC | In the panel open «If it does not open from colleagues' PCs»: it has the command for the firewall and a test to run on the other PC. |

The full guide is in [GUIDE.md](GUIDE.md): backups, email, updates, certificates and process design. In the program, open it from «Help».

## What it does

- **Dashboard:** your tasks first, then quick links that depend on your role and clickable charts, including requests by status and by procedure.
- **Process editor:** BPMN diagrams with lanes, tasks and gateways. Changes stay in a draft until you publish them.
- **Form editor:** text, dates, amounts, choices, tables with rows, calculated fields, lists, images and multiple attachments.
- **Who does each task:** the people with the lane's role, another group, a specific user, whoever started the request, or a person stored in a variable, such as whoever filled in an earlier form.
- **Where it stands:** every request shows the process diagram, with the steps done and the point where it is now.
- **Documents:** mail merge with the request data, as PDF and Word, also starting from an HTML file.
- **Email:** automatic notices, with any SMTP server.
- **Tables:** requests and tasks you can filter and export to Excel or PDF.
- **Reports:** ready-made PDF prints with filters and a preview. Everyone has the dossier of a request, the list of requests, their own tasks and a summary with charts. Administrators also have procedure times, stalled tasks, workload, the sheet of a procedure, the register of interventions, and people and groups.
- **Administration:** roles, lists and the history of every step. The administrator can reassign a task, correct the data entered, change the attachments and send a request back.
- **Control panel:** a separate program that shows whether everything works, starts and stops the program, opens it to the network, makes and restores backups, installs new versions and manages the certificate. It can also be used from another computer on the network.
- **Languages:** English and Italian, chosen by each person, with a text editor and language files to import and export. Dates, numbers, currency and units of measurement follow the language.
- **Network use:** opened to colleagues from the control panel, with or without an encryption certificate, plus backups and updates that check that no data is lost.

### Where a request stands

![The process diagram, with the steps done in green and the current point](docs/immagini/disegno.png)

### Designing processes and forms

![The process editor](docs/immagini/editor_disegno.png)

![The form editor](docs/immagini/editor_moduli.png)

A task assigned to the person stored in a variable:

![The task settings, with «Who does it» set to a variable](docs/immagini/variabili.png)

### Reports and prints

![The Reports page, with the prints for everyone and for administrators](docs/immagini/report.png)

![Two prints: the summary with charts and the dossier of a request](docs/immagini/stampe.png)

### Tables to export to Excel or PDF

![Purchase requests in a table](docs/immagini/tabelle.png)

### Language editor

![The program's texts, with their translation](docs/immagini/lingue.png)

### Control panel

![The panel, with the live and the test environment](docs/immagini/pannello.png)

## Project status

The current version is 1.20.0. The news of each version is in [CHANGELOG.md](CHANGELOG.md). The automated tests pass on Linux, with SQLite and PostgreSQL. They have not been run on Windows yet: if something does not work there, please open an [issue](https://github.com/lefotosbagliate-png/myprocessmaker/issues).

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
