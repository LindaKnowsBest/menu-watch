# Menu Watch

A small website that shows when restaurants I follow add new dishes or change
their menus.

Once a day, GitHub runs `fetch.py`. It downloads each restaurant's menu page,
compares it with last time, and saves what changed. The website in `docs/`
shows the changes.

## Files

| File | What it is |
| --- | --- |
| `restaurants.json` | The list of restaurants to follow. **Edit this.** |
| `fetch.py` | Downloads the menus and finds the changes. |
| `menus/` | The last saved text of each menu, one file per restaurant. |
| `docs/` | The website: `index.html`, `style.css`, `app.js` and `data.json` (written by `fetch.py`). |
| `.github/workflows/check-menus.yml` | Tells GitHub to run `fetch.py` every day and publish the website. |

## Adding a restaurant

Add an entry to `restaurants.json`:

```json
[
  {
    "name": "Restaurant name",
    "url": "https://their-website.lt/menu",
    "start_text": "",
    "end_text": ""
  },
  {
    "name": "Another restaurant",
    "url": "https://another.lt/meniu",
    "start_text": "Starters",
    "end_text": "Opening hours"
  }
]
```

- `url` is the page where the menu is, not the home page.
- `start_text` and `end_text` are optional. If the page has other text that
  changes often (news, events, today's date), put a word from the start of the
  menu in `start_text` and a word from just after the menu in `end_text`. Only
  the text between them is compared.
- `city` is optional and is shown next to the name on the website.
- `skip` is for a restaurant you want on the list but that can't be checked,
  for example one with its menu only on Instagram. Write the reason in it:
  `"skip": "Only on Instagram."` The website shows it as "Not checked".
- Every entry except the last one needs a comma after its `}`.

Then run `python fetch.py` and open the restaurant's file in `menus/`. If it
contains the dishes, it works. If it is almost empty, the menu is probably a
picture or loaded by JavaScript, and this checker can't read it.

### PDF menus

The checker reads the dishes in a PDF with the `pdftotext` program. It comes
with Git for Windows, and GitHub installs it before each check. It only looks
at the text again when the PDF file itself changes. A PDF made of pictures
can't be read: for those it only notices when the file is replaced.

- If `url` is the PDF itself, nothing else is needed.
- If a page links to the PDF, use the page as `url` and add `pdf_link`: a word
  from the link's text or the PDF's file name. This is better, because when the
  restaurant uploads a new menu with a new address, the checker follows the link
  to the new file.

```json
  {
    "name": "Motif",
    "url": "https://www.motif.lt/",
    "pdf_link": "À la carte"
  }
```

If a PDF menu is printed in two columns side by side and the dishes come out
mixed up, add `"pdf_columns": true`. `start_text` and `end_text` work for
PDFs too.

### Menus in a pop-up or a "View menu" button

Many restaurant sites show the menu from another website inside a box on
their own page. The checker only reads the page itself, so find the menu's
own address. Open the menu, then right-click it and choose "Open frame in
new tab" (or ask Claude to look at the page for you).

## Running it on your computer

```powershell
python fetch.py
```

To see the website, start a small local web server and open
http://localhost:8000:

```powershell
python -m http.server 8000 --directory docs
```

(Opening `docs/index.html` directly doesn't work, because the browser won't let
the page read `data.json` from a file.)

## Putting it on GitHub

1. Create a repository on GitHub and push this folder to it.
2. On GitHub, go to **Settings → Pages** and set **Source** to **GitHub Actions**.
3. Go to **Actions → Check menus → Run workflow** to run the first check.

The website appears at `https://<your-username>.github.io/<repository-name>/`.

After that, it runs by itself every day at 06:00 UTC, and also every time you
push a change. When it finds menu changes, GitHub saves them to the repository,
so run `git pull` before you start editing, to get them.

## Good to know

- It checks each page once a day and follows each site's `robots.txt` (the
  file where websites say what bots may read).
- The website shows each restaurant's latest menu in a fold-out under its
  name. It guesses which lines are headings, dishes, descriptions and prices,
  so an odd menu layout can look a little off.
- Menus that are pictures, and menus on Instagram or Facebook, are not
  supported.
- If nothing new is saved for 60 days, GitHub pauses the daily run and sends
  you an email. Click **Enable workflow** in the Actions tab to restart it.
