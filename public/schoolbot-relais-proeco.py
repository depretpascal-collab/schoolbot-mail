#!/usr/bin/env python3
"""SchoolBot Relais ProEco - lire ProEco (base ou fichier) pour SchoolBot, et l'inverse.

Programme de bureau autonome : il ne lit aucune boîte mail, ne demande aucune
autorisation Microsoft et n'envoie rien sur Internet. La base ProEco n'est ouverte
qu'en lecture seule, avec le compte externe officiel fourni par Infodidac. Développé par Educlan Asbl.
Aucune dépendance (Python 3.8+).

Lancer : double-clic sur SchoolBot Relais ProEco (ou python schoolbot-relais-proeco.py)
"""
import os, re, sys, csv, io, json, time, base64, zipfile, subprocess, threading, urllib.parse, urllib.request, webbrowser
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.etree import ElementTree as ET

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"

# Numéro de version : à augmenter à chaque nouvelle version, en même temps que la clé "relais" de version.json
VERSION = "1.2"
PORT = 8766
DONATION_URL = "https://educlan.org/adhesion"
SCHOOLBOT_URL = "https://schoolbot.be"
GITHUB_REPO = "depretpascal-collab/schoolbot-mail"

APP_DIR = os.path.join(os.path.expanduser("~"), ".schoolbot-relais")
STATE_PATH = os.path.join(APP_DIR, "state.json")
MAX_BYTES = 40 * 1024 * 1024  # 40 Mo : au-delà, on refuse plutôt que de faire planter la machine

# ---------- Rôles : ce que SchoolBot sait lire ----------
ROLES = {
    "nom": "Nom",
    "prenom": "Prénom",
    "matricule": "Matricule",
    "email": "E-mail",
    "classe": "Classe",
    "fonction": "Fonction",
    "discipline": "Discipline",
    "etablissement": "Établissement",
    "annee": "Année",
    "naissance": "Date de naissance",
    "regime": "Régime",
    "local": "Local",
    "ignore": "Ne pas importer",
}

# ---------- Modèles : colonnes ProEco les plus courantes, écrites sans accents ----------
PRESETS = {
    "enseignants": {
        "label": "Enseignants",
        "hint": "Attributions, titulaires, équipes éducatives",
        "order": ["nom", "prenom", "matricule", "email", "fonction", "discipline", "classe", "etablissement"],
        "required": ["nom"],
        "keys": ["nom", "prenom", "matricule"],
        "synonyms": {
            "nom": ("nom", "nom de famille", "lastname", "last name", "name", "naam", "nom complet"),
            "prenom": ("prenom", "first name", "firstname", "voornaam", "given name", "initials"),
            "matricule": ("matricule", "matric", "numero national", "nis", "identification number", "code personne", "person code"),
            "email": ("email", "e mail", "adresse email", "courriel", "mail", "adresse electronique"),
            "classe": ("classe", "class", "groupe", "section", "klasse"),
            "fonction": ("fonction", "role", "qualite", "function", "statut", "hoedanigheid"),
            "discipline": ("discipline", "cours", "subject", "course", "matiere", "vak"),
            "etablissement": ("etablissement", "ecole", "school", "implantation", "institute", "institusi"),
        },
    },
    "eleves": {
        "label": "Élèves",
        "hint": "Listes d'inscrits, classes d'élèves",
        "order": ["nom", "prenom", "matricule", "classe", "naissance", "regime", "email", "etablissement"],
        "required": ["nom", "classe"],
        "keys": ["nom", "prenom", "matricule", "classe"],
        "synonyms": {
            "nom": ("nom", "nom de famille", "lastname", "last name", "name", "naam"),
            "prenom": ("prenom", "first name", "firstname", "voornaam", "given name"),
            "matricule": ("matricule", "matric", "numero national", "nis", "identification number", "student number", "code student"),
            "email": ("email", "e mail", "adresse email", "courriel", "mail"),
            "classe": ("classe", "class", "groupe", "section", "klasse"),
            "naissance": ("date de naissance", "datenaiss", "birth date", "birthday", "geboortedatum", "naissance"),
            "regime": ("regime", "type", "statut", "regime scol"),
            "etablissement": ("etablissement", "ecole", "school", "implantation"),
        },
    },
    "classes": {
        "label": "Classes",
        "hint": "Classes, années, titulaires",
        "order": ["classe", "annee", "fonction", "local", "etablissement"],
        "required": ["classe"],
        "keys": ["classe", "annee"],
        "synonyms": {
            "classe": ("classe", "class", "groupe", "section", "klasse"),
            "annee": ("annee", "year", "annee scolaire", "school year", "academisch jaar"),
            "fonction": ("titulaire", "fonction", "role", " titulaire", "houder"),
            "local": ("local", "salle", "room", "lokaal"),
            "etablissement": ("etablissement", "ecole", "school", "implantation"),
        },
    },
}

# ---------- Sens de l'échange ----------
DIRECTIONS = {
    "proeco_schoolbot": {"label": "ProEco → SchoolBot",
                         "hint": "Lire un export ProEco et préparer le fichier pour SchoolBot"},
    "schoolbot_proeco": {"label": "SchoolBot → ProEco",
                         "hint": "Lire une liste SchoolBot et préparer le fichier d'import ProEco"},
}

TABLE = {"name": "", "headers": [], "rows": [], "mapping": [], "preset": "enseignants",
         "direction": "proeco_schoolbot"}


# ---------- Lecture des fichiers ----------
def norm(s):
    """Minuscules, sans accents ni ponctuation : 'Nom de famille ' -> 'nom de famille'."""
    s = unicodedata.normalize("NFD", str(s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def decode_bytes(raw):
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1", "replace"), "latin-1"


def sniff(text):
    sample = "\n".join(text.splitlines()[:20])
    try:
        return csv.Sniffer().sniff(sample, delimiters=";,\t|").delimiter
    except Exception:
        counts = {d: sample.count(d) for d in (";", ",", "\t", "|")}
        return max(counts, key=counts.get) or ","


def read_delimited(text):
    delim = sniff(text)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any((c or "").strip() for c in r)]
    if not rows:
        raise ValueError("Aucune ligne lisible dans ce fichier.")
    headers = [(c or "").strip() for c in rows[0]]
    body = [list(r) for r in rows[1:]]
    width = max([len(headers)] + [len(r) for r in body])
    headers += [""] * (width - len(headers))
    body = [r + [""] * (width - len(r)) for r in body]
    for i, h in enumerate(headers):
        if not h:
            headers[i] = "Colonne %d" % (i + 1)
    return headers, body


def _col_index(ref):
    m = re.match(r"([A-Z]+)", str(ref or ""))
    if not m:
        return None
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx(raw):
    """Lit la première feuille d'un .xlsx avec la seule bibliothèque standard."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(ns + "si"):
                shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
        sheets = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            raise ValueError("Aucune feuille trouvée dans ce fichier Excel.")
        root = ET.fromstring(z.read(sheets[0]))
        out = []
        for r in root.iter(ns + "row"):
            cells, auto = {}, 0
            for c in r:
                if not c.tag.endswith("}c"):
                    continue
                i = _col_index(c.get("r"))
                if i is None:
                    i = auto
                auto = i + 1
                t, v = c.get("t"), c.find(ns + "v")
                if t == "s":
                    val = shared[int(v.text)] if v is not None and v.text else ""
                elif t == "inlineStr":
                    is_ = c.find(ns + "is")
                    val = "".join(x.text or "" for x in is_.iter(ns + "t")) if is_ is not None else ""
                else:
                    val = v.text if v is not None else ""
                cells[i] = (val or "").strip()
            if cells:
                width = max(cells) + 1
                out.append([cells.get(i, "") for i in range(width)])
    if not out:
        raise ValueError("Aucune ligne lisible dans ce fichier Excel.")
    headers = [h or ("Colonne %d" % (i + 1)) for i, h in enumerate(out[0])]
    body = [r + [""] * (len(headers) - len(r)) for r in out[1:]]
    return headers, body


def read_table(raw, name):
    if raw[:2] == b"PK":
        return read_xlsx(raw)
    if raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("Ce fichier .xls est un ancien format Excel. Ouvrez-le dans Excel ou LibreOffice, "
                         "enregistrez-le en .xlsx ou en .csv, puis réessayez.")
    text, _ = decode_bytes(raw)
    return read_delimited(text)


# ---------- Écriture d'un .xlsx sans dépendance ----------
def _col_name(j):
    s = ""
    j += 1
    while j:
        j, r = divmod(j - 1, 26)
        s = chr(65 + r) + s
    return s


def _esc(s):
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(s if s is not None else ""))
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def write_xlsx(headers, rows):
    """Fabrique un classeur .xlsx minimal, lisible par Excel, LibreOffice et ProEco."""
    def row_xml(n, values):
        cells = "".join('<c r="%s%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
                        % (_col_name(j), n, _esc(v)) for j, v in enumerate(values) if v != "")
        return '<row r="%d">%s</row>' % (n, cells)

    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
             + row_xml(1, headers)
             + "".join(row_xml(i + 2, r) for i, r in enumerate(rows))
             + "</sheetData></worksheet>")
    parts = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        "_rels/.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        "xl/workbook.xml":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Feuille1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        "xl/worksheets/sheet1.xml": sheet,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in parts.items():
            z.writestr(name, content)
    return buf.getvalue()


# ---------- Reconnaissance des colonnes ----------
def guess_roles(headers, preset):
    syn = PRESETS[preset]["synonyms"]
    out, used = [], set()
    for h in headers:
        n = norm(h)
        best, best_len = None, 0
        for role, words in syn.items():
            if role in used:
                continue
            for w in words:
                if n == w:
                    best, best_len = role, len(w)
                    break
            if best:
                break
        if not best:
            for role, words in syn.items():
                if role in used:
                    continue
                for w in words:
                    if len(w) >= 4 and w in n and len(w) > best_len:
                        best, best_len = role, len(w)
        out.append(best or "ignore")
        if best:
            used.add(best)
    return out


def check_table(headers, rows, mapping, preset):
    p = PRESETS[preset]
    res = {"rows": len(rows), "mapped": 0, "missing": [], "duplicates": 0, "unused": []}
    for i, role in enumerate(mapping):
        if role != "ignore":
            res["mapped"] += 1
        else:
            res["unused"].append(headers[i])
    for role in p["required"]:
        if role not in mapping:
            res["missing"].append({"role": ROLES[role], "count": len(rows), "why": "colonne absente"})
            continue
        i = mapping.index(role)
        n = sum(1 for r in rows if not (r[i] or "").strip())
        if n:
            res["missing"].append({"role": ROLES[role], "count": n, "why": "valeur vide"})
    keys = [r for r in p["keys"] if r in mapping]
    if keys:
        idx = [mapping.index(r) for r in keys]
        seen, dups = set(), 0
        for r in rows:
            k = tuple(norm(r[i]) for i in idx)
            if k in seen:
                dups += 1
            seen.add(k)
        res["duplicates"] = dups
    return res


def build_rows(headers, rows, mapping, preset):
    p = PRESETS[preset]
    order = [r for r in p["order"] if r in mapping]
    if not order:
        raise ValueError("Aucune colonne sélectionnée pour l'export.")
    idx = {r: mapping.index(r) for r in order}
    out_headers = [ROLES[r] for r in order]
    out_rows = [[(row[idx[r]] or "").strip() for r in order] for row in rows]
    return out_headers, out_rows


def build_csv(headers, rows, mapping, preset):
    out_headers, out_rows = build_rows(headers, rows, mapping, preset)
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(out_headers)
    w.writerows(out_rows)
    return "\ufeff" + out.getvalue(), out_headers


# ---------- Base de données ProEco (Firebird) ----------
# ProEco 4 range ses données dans des bases Firebird (.FDB). Infodidac prévoit un accès direct
# officiel avec deux comptes par licence : IDD<licence>L (lecture) et IDD<licence>E (écriture),
# dont le mot de passe est remis au chef d'établissement sur demande écrite.
# Le relais n'utilise que le compte de lecture, dans une transaction en lecture seule.
PROECO_FOLDERS = ("ProEco", "ProEcoF", "ProEco4", "PROECO", "Infodidac\\ProEco")
FB_PORT = 3050
FB_MAX_ROWS = 50000
DB = {"con": None, "dsn": "", "user": "", "tables": [], "demo": False}
DB_LOCK = threading.Lock()

isc_dpb_version1, isc_dpb_user_name, isc_dpb_password, isc_dpb_lc_ctype = 1, 28, 29, 48
# Transaction : version 3, lecture seule (8 ; l'écriture serait 9), read committed, sans attente
TPB_READ_ONLY = bytes([3, 8, 15, 17, 7])
SQL_TEXT, SQL_VARYING, SQL_BLOB, SQL_ARRAY = 452, 448, 520, 540


def proeco_user(licence, write=False):
    """Nom du compte Firebird externe d'une licence ProEco : IDD1008L en lecture."""
    num = re.sub(r"\D", "", str(licence or ""))
    if not num:
        raise ValueError("Indiquez le numéro de licence ProEco (des chiffres).")
    return "IDD%s%s" % (num, "E" if write else "L")


def parse_serveur_txt(text):
    """Lit serveur.txt (racine de ProEco) : Host et DirPrinc, lignes # ignorées."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip().lower()] = v.strip()
    return {"host": out.get("host", ""), "dirprinc": out.get("dirprinc", "")}


def make_dsn(host, path):
    """Adresse d'une base : <Host>:<chemin sur le serveur>, ou le chemin seul sur le PC serveur."""
    host = (host or "").strip()
    return "%s:%s" % (host, path) if host and host.lower() not in ("localhost", "127.0.0.1") else path


def list_fdb(root, depth=2):
    found = []
    base = root.rstrip("\\/")
    for cur, dirs, files in os.walk(base):
        if cur[len(base):].count(os.sep) >= depth:
            dirs[:] = []
        for f in files:
            if f.lower().endswith(".fdb"):
                found.append(os.path.join(cur, f))
    return sorted(found)


def find_proeco(extra=None):
    """Repère les dossiers ProEco de ce PC, sans rien ouvrir d'autre que serveur.txt."""
    roots = [extra] if extra else []
    if IS_WIN:
        for drive in "CDE":
            roots += ["%s:\\%s" % (drive, n) for n in PROECO_FOLDERS]
    out, seen = [], set()
    for r in roots:
        if not r or not os.path.isdir(r) or os.path.normcase(r) in seen:
            continue
        seen.add(os.path.normcase(r))
        srv = {"host": "", "dirprinc": ""}
        for name in os.listdir(r):
            if name.lower() == "serveur.txt":
                try:
                    with open(os.path.join(r, name), "rb") as f:
                        srv = parse_serveur_txt(decode_bytes(f.read())[0])
                except OSError:
                    pass
        files = list_fdb(r)
        bases = []
        for f in files:
            # Sur un poste client, la base est décrite par le chemin qu'elle a sur le serveur
            rel = os.path.relpath(f, r)
            target = os.path.join(srv["dirprinc"], rel) if srv["dirprinc"] else f
            bases.append({"name": os.path.basename(f), "dsn": make_dsn(srv["host"], target)})
        out.append({"path": r, "host": srv["host"] or "localhost", "dirprinc": srv["dirprinc"], "bases": bases})
    return out


def find_client():
    """Bibliothèque cliente Firebird déjà installée par ProEco (aucun téléchargement)."""
    cands = [os.environ.get("RELAIS_FBCLIENT", "")]
    if IS_WIN:
        import glob
        pf = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")]
        for p in pf:
            if p:
                cands += sorted(glob.glob(os.path.join(p, "Firebird", "*", "fbclient.dll")), reverse=True)
                cands += sorted(glob.glob(os.path.join(p, "Firebird", "*", "bin", "fbclient.dll")), reverse=True)
        win = os.environ.get("SystemRoot", r"C:\Windows")
        cands += [os.path.join(win, "System32", n) for n in ("fbclient.dll", "gds32.dll")]
    return [c for c in cands if c and os.path.isfile(c)]


def port_open(host, port=FB_PORT, timeout=2.0):
    import socket
    try:
        with socket.create_connection((host or "localhost", port), timeout=timeout):
            return True
    except OSError:
        return False


class Firebird:
    """Client Firebird minimal, en lecture seule, par-dessus la bibliothèque déjà installée."""

    def __init__(self, dsn, user, password, lib_path=None):
        import ctypes as C
        self.C = C
        libs = [lib_path] if lib_path else find_client()
        if not libs:
            raise RuntimeError("Bibliothèque Firebird introuvable sur ce PC (fbclient.dll). "
                               "Lancez le relais sur un PC où ProEco est installé.")
        self.lib, last = None, None
        for path in libs:
            try:
                self.lib = (C.WinDLL if IS_WIN else C.CDLL)(path)
                break
            except OSError as e:  # typiquement : bibliothèque 32 bits avec un relais 64 bits
                last = e
        if self.lib is None:
            raise RuntimeError("La bibliothèque Firebird trouvée n'est pas utilisable par ce programme "
                               "(version 32 bits ?) : %s" % last)
        self.status = (C.c_ssize_t * 20)()
        self.db = C.c_uint(0)
        self.tr = C.c_uint(0)
        dpb = bytes([isc_dpb_version1])
        for code, val in ((isc_dpb_user_name, user), (isc_dpb_password, password), (isc_dpb_lc_ctype, "NONE")):
            b = val.encode("latin-1", "replace")[:255]
            dpb += bytes([code, len(b)]) + b
        name = dsn.encode("latin-1", "replace")
        self._ok(self.lib.isc_attach_database(self.status, C.c_short(len(name)), name, C.byref(self.db),
                                              C.c_short(len(dpb)), dpb))

        class TEB(C.Structure):
            _fields_ = [("db", C.POINTER(C.c_uint)), ("len", C.c_long), ("tpb", C.c_char_p)]
        teb = TEB(C.pointer(self.db), len(TPB_READ_ONLY), TPB_READ_ONLY)
        self._ok(self.lib.isc_start_multiple(self.status, C.byref(self.tr), C.c_short(1), C.byref(teb)))

    def _ok(self, rc):
        if not rc and not (self.status[0] == 1 and self.status[1]):
            return
        C = self.C
        buf, msgs = C.create_string_buffer(512), []
        vec = C.cast(self.status, C.POINTER(C.c_ssize_t))
        pvec = C.pointer(vec)
        interp = getattr(self.lib, "fb_interpret", None)
        for _ in range(8):
            n = interp(buf, C.c_uint(512), pvec) if interp else self.lib.isc_interprete(buf, pvec)
            if not n:
                break
            msgs.append(buf.value.decode("latin-1", "replace"))
        text = " ".join(msgs) or "erreur Firebird %s" % rc
        if "user name and password" in text:
            text = "Compte ou mot de passe refusé par ProEco. Vérifiez le numéro de licence et le mot de passe remis par Infodidac."
        raise RuntimeError(text)

    def query(self, sql, limit=FB_MAX_ROWS):
        """Exécute une lecture et rend (colonnes, lignes) en texte. Les images et documents sont ignorés."""
        C = self.C

        class XSQLVAR(C.Structure):
            _fields_ = [("sqltype", C.c_short), ("sqlscale", C.c_short), ("sqlsubtype", C.c_short),
                        ("sqllen", C.c_short), ("sqldata", C.c_void_p), ("sqlind", C.POINTER(C.c_short)),
                        ("sqlname_length", C.c_short), ("sqlname", C.c_char * 32),
                        ("relname_length", C.c_short), ("relname", C.c_char * 32),
                        ("ownname_length", C.c_short), ("ownname", C.c_char * 32),
                        ("aliasname_length", C.c_short), ("aliasname", C.c_char * 32)]

        def sqlda(n):
            class XSQLDA(C.Structure):
                _fields_ = [("version", C.c_short), ("sqldaid", C.c_char * 8), ("sqldabc", C.c_int),
                            ("sqln", C.c_short), ("sqld", C.c_short), ("sqlvar", XSQLVAR * n)]
            d = XSQLDA()
            d.version, d.sqln = 1, n
            return d

        stmt = C.c_uint(0)
        self._ok(self.lib.isc_dsql_allocate_statement(self.status, C.byref(self.db), C.byref(stmt)))
        try:
            q = sql.encode("latin-1", "replace")
            da = sqlda(1)
            self._ok(self.lib.isc_dsql_prepare(self.status, C.byref(self.tr), C.byref(stmt), C.c_ushort(len(q)), q,
                                               C.c_ushort(3), C.byref(da)))
            if da.sqld > da.sqln:
                da = sqlda(da.sqld)
                self._ok(self.lib.isc_dsql_describe(self.status, C.byref(stmt), C.c_ushort(1), C.byref(da)))
            n = da.sqld
            names, bufs, inds, skip = [], [], [], []
            for i in range(n):
                v = da.sqlvar[i]
                names.append((v.aliasname[:v.aliasname_length] or v.sqlname[:v.sqlname_length]).decode("latin-1").strip())
                base = v.sqltype & ~1
                skip.append(base in (SQL_BLOB, SQL_ARRAY))
                if not skip[-1]:
                    # Tout est demandé à Firebird sous forme de texte : dates, nombres, codes
                    if base not in (SQL_TEXT, SQL_VARYING):
                        v.sqllen = 64
                    v.sqltype = SQL_VARYING + 1
                buf = C.create_string_buffer(max(v.sqllen, 8) + 2)
                ind = C.c_short(0)
                v.sqldata = C.cast(buf, C.c_void_p)
                v.sqlind = C.pointer(ind)
                bufs.append(buf)
                inds.append(ind)
            self._ok(self.lib.isc_dsql_execute(self.status, C.byref(self.tr), C.byref(stmt), C.c_ushort(1), None))
            rows = []
            while len(rows) < limit:
                rc = self.lib.isc_dsql_fetch(self.status, C.byref(stmt), C.c_ushort(1), C.byref(da))
                if rc == 100:
                    break
                self._ok(rc)
                row = []
                for i in range(n):
                    if skip[i] or inds[i].value < 0:
                        row.append("")
                        continue
                    raw = bufs[i].raw
                    ln = int.from_bytes(raw[:2], "little")
                    row.append(decode_bytes(raw[2:2 + ln])[0].strip())
                rows.append(row)
            return names, rows
        finally:
            self.lib.isc_dsql_free_statement(self.status, C.byref(stmt), C.c_ushort(2))

    def close(self):
        try:
            if self.tr.value:
                self.lib.isc_rollback_transaction(self.status, self.C.byref(self.tr))
            if self.db.value:
                self.lib.isc_detach_database(self.status, self.C.byref(self.db))
        except Exception:
            pass


FB_TYPES = {7: "nombre", 8: "nombre", 16: "nombre", 10: "nombre", 27: "nombre", 12: "date",
            13: "heure", 35: "date et heure", 14: "texte", 37: "texte", 261: "document ou image", 23: "oui/non"}


def db_schema(con, counts=True):
    """Plan de la base : tables, colonnes et nombre de lignes. Aucune donnée d'élève n'est lue."""
    _, rows = con.query(
        "SELECT rf.RDB$RELATION_NAME, rf.RDB$FIELD_NAME, f.RDB$FIELD_TYPE, f.RDB$FIELD_LENGTH "
        "FROM RDB$RELATION_FIELDS rf "
        "JOIN RDB$RELATIONS r ON r.RDB$RELATION_NAME = rf.RDB$RELATION_NAME "
        "JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE "
        "WHERE COALESCE(r.RDB$SYSTEM_FLAG, 0) = 0 AND r.RDB$VIEW_BLR IS NULL "
        "ORDER BY rf.RDB$RELATION_NAME, rf.RDB$FIELD_POSITION", limit=200000)
    tables = {}
    for t, col, typ, ln in rows:
        kind = FB_TYPES.get(int(typ or 0), "autre")
        if kind == "texte" and ln:
            kind = "texte (%s)" % ln
        tables.setdefault(t, {"name": t, "columns": [], "rows": None})["columns"].append({"name": col, "type": kind})
    out = list(tables.values())
    if counts:
        for t in out:
            try:
                t["rows"] = int(con.query('SELECT COUNT(*) FROM "%s"' % t["name"])[1][0][0])
            except Exception:
                t["rows"] = None
    return out


def schema_report(dsn, user, tables):
    """Texte à transmettre pour régler les correspondances : noms de tables et de colonnes uniquement."""
    lines = ["SchoolBot Relais ProEco %s - plan de la base ProEco" % VERSION,
             "Base : %s" % os.path.basename(dsn.replace("\\", "/")),
             "Compte : %s (lecture seule)" % user,
             "Ce fichier ne contient que des noms de tables et de colonnes, aucune donnée d'élève ou d'enseignant.", ""]
    for t in tables:
        lines.append("[%s] %s ligne(s)" % (t["name"], "?" if t["rows"] is None else t["rows"]))
        lines += ["  - %s : %s" % (c["name"], c["type"]) for c in t["columns"]]
        lines.append("")
    return "\r\n".join(lines)


# ---------- Démonstration : une école inventée, pour montrer le relais sans aucun code d'accès ----------
DEMO_SCHOOL = "École fictive des Tilleuls"
DEMO = {
    "ETUD": {"preset": "eleves", "headers": ["MATRIC", "NOM", "PRENOM", "CLASSE", "DATENAISS", "REGIME"], "rows": [
        ["D0001", "Lambert", "Zoé", "1A", "12/03/2014", "Externe"],
        ["D0002", "Dubois", "Noah", "1A", "27/08/2014", "Demi-pensionnaire"],
        ["D0003", "Peeters", "Élise", "1A", "05/11/2014", "Externe"],
        ["D0004", "Renard", "Hugo", "1B", "19/01/2014", "Externe"],
        ["D0005", "Maes", "Inès", "1B", "30/06/2014", "Demi-pensionnaire"],
        ["D0006", "Lejeune", "Théo", "1B", "08/09/2014", "Externe"],
        ["D0007", "Claes", "Léa", "2A", "14/02/2013", "Externe"],
        ["D0008", "Simon", "Adam", "2A", "22/05/2013", "Demi-pensionnaire"],
        ["D0009", "Dupont", "Maëlle", "2A", "03/10/2013", "Externe"],
        ["D0010", "Willems", "Sacha", "2B", "17/04/2013", "Externe"],
        ["D0011", "Marchal", "Chloé", "2B", "09/12/2013", "Demi-pensionnaire"],
        ["D0012", "Noël", "Gabriel", "2B", "25/07/2013", "Externe"]]},
    "PERSONNEL": {"preset": "enseignants", "headers": ["MATRIC", "NOM", "PRENOM", "FONCTION", "COURS", "CLASSE"], "rows": [
        ["P001", "Fontaine", "Claire", "Titulaire", "Français", "1A"],
        ["P002", "Jacobs", "Marc", "Titulaire", "Mathématiques", "1B"],
        ["P003", "Henry", "Sophie", "Titulaire", "Sciences", "2A"],
        ["P004", "Collard", "Julien", "Titulaire", "Histoire", "2B"],
        ["P005", "Vermeulen", "Anne", "Enseignante", "Néerlandais", "1A"],
        ["P006", "Gérard", "Paul", "Enseignant", "Éducation physique", "2A"]]},
    "CLASSES": {"preset": "classes", "headers": ["CLASSE", "ANNEE", "TITULAIRE", "LOCAL"], "rows": [
        ["1A", "1", "Fontaine Claire", "101"], ["1B", "1", "Jacobs Marc", "102"],
        ["2A", "2", "Henry Sophie", "201"], ["2B", "2", "Collard Julien", "202"]]},
}


def demo_start():
    """Charge l'école inventée à la place d'une base ProEco. Aucune base réelle n'est ouverte."""
    with DB_LOCK:
        if DB["con"]:
            DB["con"].close()
        tables = [{"name": k, "rows": len(t["rows"]),
                   "columns": [{"name": h, "type": "texte"} for h in t["headers"]]} for k, t in DEMO.items()]
        DB.update(con=None, dsn="DEMONSTRATION.FDB", user="démonstration", tables=tables, demo=True)
    return {"school": DEMO_SCHOOL, "dsn": DB["dsn"], "user": DB["user"],
            "tables": [{"name": t["name"], "columns": len(t["columns"]), "rows": t["rows"]} for t in tables]}


def demo_stop():
    with DB_LOCK:
        if DB["demo"]:
            DB.update(dsn="", user="", tables=[], demo=False)
    TABLE.update(name="", headers=[], rows=[], mapping=[])
    return {"ok": True}


def db_connect(dsn, licence, password, lib_path=None):
    """Ouvre la base avec le compte de lecture de la licence. Le mot de passe n'est jamais enregistré."""
    dsn = (dsn or "").strip()
    if not dsn:
        raise ValueError("Indiquez la base ProEco à ouvrir.")
    if not password:
        raise ValueError("Indiquez le mot de passe remis par Infodidac.")
    user = proeco_user(licence)
    with DB_LOCK:
        if DB["con"]:
            DB["con"].close()
            DB.update(con=None, tables=[])
        con = Firebird(dsn, user, password, lib_path)
        try:
            tables = db_schema(con)
        except Exception:
            con.close()
            raise
        DB.update(con=con, dsn=dsn, user=user, tables=tables, demo=False)
    return {"dsn": dsn, "user": user,
            "tables": [{"name": t["name"], "columns": len(t["columns"]), "rows": t["rows"]} for t in tables]}


def db_table(name):
    """Lit une table entière. Le nom doit être l'un de ceux du plan de la base."""
    if DB["demo"] and name in DEMO:
        return list(DEMO[name]["headers"]), [list(r) for r in DEMO[name]["rows"]]
    if not DB["con"]:
        raise RuntimeError("Connectez-vous d'abord à la base ProEco.")
    t = next((t for t in DB["tables"] if t["name"] == name), None)
    if not t:
        raise ValueError("Table inconnue dans cette base.")
    cols = [c["name"] for c in t["columns"] if c["type"] != "document ou image"]
    with DB_LOCK:
        return DB["con"].query('SELECT %s FROM "%s"' % (", ".join('"%s"' % c for c in cols), name))


# ---------- État et mise à jour ----------
def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass


def _vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))) or (0,)


def check_update():
    """Lit version.json sur GitHub. Seul un numéro de version est lu : aucune donnée n'est envoyée."""
    res = {"current": VERSION, "available": False}
    if not GITHUB_REPO:
        return res
    try:
        url = "https://raw.githubusercontent.com/%s/main/version.json" % GITHUB_REPO
        with urllib.request.urlopen(url, timeout=5) as r:
            info = json.loads(r.read().decode("utf-8"))
        relais = info.get("relais") or {}
        latest = str(relais.get("version", ""))
        res.update(latest=latest, notes=relais.get("notes", ""),
                   url=relais.get("url") or "https://github.com/%s/releases/latest" % GITHUB_REPO,
                   available=_vtuple(latest) > _vtuple(VERSION))
    except Exception:
        pass
    return res


def desktop_shortcut():
    """Crée l'icône sur le bureau au premier lancement de l'application (.exe / .app)."""
    if not getattr(sys, "frozen", False):
        return
    try:
        home = os.path.expanduser("~")
        if IS_WIN:
            desk = subprocess.check_output(["powershell", "-NoProfile", "-Command",
                                            "[Environment]::GetFolderPath('Desktop')"],
                                           creationflags=0x08000000, text=True).strip() or os.path.join(home, "Desktop")
            lnk = os.path.join(desk, "SchoolBot Relais ProEco.lnk")
            if os.path.exists(lnk):
                return
            exe = sys.executable
            ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');$s.TargetPath='{exe}';"
                  f"$s.WorkingDirectory='{os.path.dirname(exe)}';$s.IconLocation='{exe},0';$s.Save()")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)
        elif IS_MAC:
            app = os.path.abspath(os.path.join(sys.executable, "..", "..", ".."))
            link = os.path.join(home, "Desktop", "SchoolBot Relais ProEco")
            if app.endswith(".app") and not os.path.lexists(link):
                os.symlink(app, link)
    except Exception:
        pass


PAGE = """<!doctype html><html lang="fr"><meta charset="utf-8"><title>SchoolBot Relais ProEco</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--bg:#f6f4ef;--card:#ffffff;--bd:#e6e1d6;--fg:#1e2430;--mut:#6b7280;--ac:#2563eb;--ac2:#1d4ed8;--amber:#f59e0b;
--red:#dc2626;--org:#ea580c;--yel:#ca8a04;--grn:#16a34a}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;font:15px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif;color:var(--fg);
background:radial-gradient(900px 420px at 85% -10%,#dbe7ff 0%,transparent 60%),radial-gradient(700px 400px at -5% 110%,#fdeecd 0%,transparent 55%),var(--bg);background-attachment:fixed}
header{position:sticky;top:0;z-index:5;display:flex;gap:12px;align-items:center;padding:12px 24px;background:rgba(246,244,239,.85);backdrop-filter:blur(12px);border-bottom:1px solid var(--bd)}
.brand{display:flex;align-items:center;gap:10px;flex:1;font-weight:800;font-size:17px;letter-spacing:-.01em}
.brand small{font-weight:400;color:var(--mut);font-size:12px}
.brandlogo{height:26px;width:auto;border-radius:7px}
button{font:inherit;font-weight:600;cursor:pointer;border:0;border-radius:12px;padding:9px 16px;color:#fff;background:var(--ac);box-shadow:0 4px 14px -4px rgba(37,99,235,.45);transition:transform .15s,background .15s}
button:hover{background:var(--ac2);transform:translateY(-1px)}
button.g{background:var(--card);color:var(--fg);border:1px solid var(--bd);box-shadow:none}
button.g:hover{background:#f0ede6}
button[disabled]{opacity:.5;cursor:default;transform:none}
.donate{background:var(--amber);color:var(--fg);box-shadow:none;white-space:nowrap}
.donate:hover{background:var(--yel);color:var(--card)}
main{max-width:1000px;margin:auto;padding:26px 24px 60px}
.panel{background:var(--card);border:1px solid var(--bd);border-radius:18px;padding:22px 24px;box-shadow:0 10px 30px -18px rgba(30,36,48,.25);margin-bottom:18px;animation:in .35s ease}
@keyframes in{from{opacity:0;transform:translateY(8px)}}
.panel[hidden]{display:none}
.label{font-size:12px;letter-spacing:.12em;font-weight:700;color:var(--mut);margin-bottom:12px}
h2{margin:0;font-size:24px;letter-spacing:-.02em}
p{margin:6px 0;color:var(--mut)}
.chips{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;margin-top:14px}
.chip{padding:14px 16px;border-radius:14px;background:var(--card);border:1px solid var(--bd);cursor:pointer;transition:.15s}
.chip:hover{border-color:var(--ac);box-shadow:0 6px 18px -10px rgba(37,99,235,.4)}
.chip.on{border-color:var(--ac);background:#e3ecfd}
.chip b{display:block;font-size:16px}.chip small{color:var(--mut);font-size:12px}
input[type=file]{font:inherit;padding:10px;border:1px dashed var(--bd);border-radius:12px;width:100%;background:#fbfaf7}
.note{font-size:12px;color:var(--mut);margin:8px 0 0}
table{width:100%;border-collapse:collapse}
th{text-align:left;font-size:12px;letter-spacing:.08em;color:var(--mut);text-transform:uppercase;padding:6px 8px;border-bottom:1px solid var(--bd)}
td{padding:7px 8px;border-bottom:1px solid #f0ede6;vertical-align:middle}
td b{font-weight:600}
select{font:inherit;padding:8px 10px;border:1px solid var(--bd);border-radius:10px;background:#fff;color:var(--fg);width:100%}
select:focus{outline:2px solid rgba(37,99,235,.35);border-color:var(--ac)}
#fmt{width:auto;min-width:250px}
.dbform{display:grid;grid-template-columns:2fr 1fr 1fr auto;gap:12px;align-items:end;margin:14px 0 4px}
.dbform label{font-size:12px;color:var(--mut);font-weight:600}
.dbform input{display:block;width:100%;margin-top:4px;font:inherit;padding:8px 10px;border:1px solid var(--bd);border-radius:10px;background:#fff;color:var(--fg)}
.dbform input:focus{outline:2px solid rgba(37,99,235,.35);border-color:var(--ac)}
#dbbody button{padding:5px 12px;font-size:13px}
@media(max-width:800px){.dbform{grid-template-columns:1fr}}
.proofs{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:14px}
.proofs div{padding:14px 16px;border-radius:14px;background:#f1f8f3;border:1px solid #cfe6d6}
.proofs b{display:block;color:#14532d}.proofs span{font-size:13px;color:var(--mut)}
#demobar{margin-bottom:18px;padding:10px 16px;border-radius:14px;background:#fff7e6;border:1px solid #f3c56b;font-size:14px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
#demobar[hidden]{display:none}#demobar button{margin-left:auto;padding:5px 12px;font-size:13px}
.stat.safe{background:#f1f8f3;border-color:#cfe6d6}.stat.safe b{color:#14532d}
.stats{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:12px}
.stat{flex:1;min-width:130px;padding:12px 14px;border-radius:14px;background:#fbfaf7;border:1px solid var(--bd)}
.stat b{display:block;font-size:22px}.stat span{color:var(--mut);font-size:12px}
.errs{margin:0;padding-left:18px;color:var(--org);font-size:14px}
.errs li{margin:4px 0}
.ok{color:var(--grn);font-weight:600}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
#st{color:var(--mut);font-size:13px}
#upd{display:none;margin:0 auto 16px;max-width:1000px;padding:12px 16px;border-radius:14px;background:#fff7e6;border:1px solid #f3c56b;font-size:14px}
@media(max-width:700px){header{padding:12px;gap:8px;flex-wrap:wrap}.brand{flex-basis:100%}main{padding:16px 12px 40px}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
<header><div class="brand"><img class="brandlogo" src="data:image/png;base64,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" alt=""><span>SchoolBot Relais ProEco</span><small>développé par Educlan Asbl</small></div>
<button class="donate" onclick="donate()">♥ Faire un don</button><button class="g" onclick="schoolbot()">SchoolBot.be</button></header>
<div id="upd"></div>
<main>
<div id="demobar" hidden><b>Démonstration</b> — école inventée, aucun élève ni enseignant réel. <button class="g" onclick="demoStop()">Quitter la démonstration</button></div>
<section class="panel"><div class="label">PROECO RESTE VOTRE LOGICIEL OFFICIEL</div>
<h2>Utilisez SchoolBot sans rien changer à ProEco</h2>
<div class="proofs">
<div><b>ProEco n'est jamais modifié</b><span>Le relais ne fait que lire. Vos envois et documents officiels continuent de partir de ProEco, comme aujourd'hui.</span></div>
<div><b>SchoolBot reçoit une copie</b><span>Élèves, enseignants et classes sont repris tels quels : aucune liste à retaper.</span></div>
<div><b>Tout reste sur ce PC</b><span>Le relais n'envoie rien sur internet et ne touche à aucune boîte mail.</span></div>
</div>
<div class="row" style="margin-top:14px"><button id="demobtn" onclick="demoStart()">Voir la démonstration</button><span class="note">Avec une école inventée : aucun code d'accès n'est nécessaire.</span></div></section>
<section class="panel"><div class="label">1 · SENS DE L'ÉCHANGE</div>
<h2>Dans quel sens allez-vous travailler ?</h2>
<p>Le relais lit un fichier, vous laisse vérifier ses colonnes, puis produit le fichier attendu de l'autre côté. Rien ne quitte votre ordinateur.</p>
<div class="chips" id="dirs"></div></section>

<section class="panel"><div class="label">2 · TYPE DE LISTE</div>
<div class="chips" id="datasets"></div></section>

<section class="panel"><div class="label">3 · DONNÉES À LIRE</div>
<h2>Directement dans la base ProEco</h2>
<p id="dbmsg">Recherche de ProEco sur ce PC…</p>
<div class="dbform">
<label>Base ProEco<input id="dbdsn" list="dblist" placeholder="SERVEUR:C:/ProEco/DataFB/ETUD.FDB" autocomplete="off"><datalist id="dblist"></datalist></label>
<label>Numéro de licence ProEco<input id="dblic" inputmode="numeric" placeholder="1008" autocomplete="off"></label>
<label>Mot de passe Infodidac<input id="dbpwd" type="password" autocomplete="off"></label>
<button id="dbbtn" onclick="dbConnect()">Se connecter en lecture seule</button>
</div>
<p class="note">Le relais ouvre la base avec le compte de lecture de votre licence : il ne peut rien y modifier. Le mot de passe n'est pas enregistré. Ce mot de passe se demande à Infodidac avec le formulaire « Demande des codes d'accès », signé par la direction.</p>
<div id="dbtables" hidden><table><thead><tr><th>Table ProEco</th><th>Colonnes</th><th>Lignes</th><th></th></tr></thead><tbody id="dbbody"></tbody></table>
<div class="row" style="margin-top:12px"><button class="g" onclick="dbReport()">Télécharger le plan de la base</button><span class="note">Noms de tables et de colonnes uniquement, sans aucune donnée.</span></div></div>
<h2 style="margin-top:22px">Ou depuis un fichier</h2>
<input type="file" id="file" accept=".csv,.tsv,.txt,.xlsx">
<p class="note" id="filemsg">Formats acceptés : .csv, .tsv, .xlsx. Un fichier .xls doit d'abord être enregistré en .xlsx ou en .csv.</p></section>

<section class="panel" id="mappanel" hidden><div class="label">4 · COLONNES RECONNUES</div>
<p class="note">Corrigez si besoin : chaque colonne du fichier devient une colonne importée, ou est ignorée.</p>
<table><thead><tr><th>Colonne du fichier</th><th>Importée comme</th></tr></thead><tbody id="mapbody"></tbody></table></section>

<section class="panel" id="checkpanel" hidden><div class="label">5 · CONTRÔLE</div>
<div class="stats" id="stats"></div><ul class="errs" id="errs"></ul></section>

<div class="row" id="exportrow" hidden><select id="fmt"><option value="csv">Fichier CSV (points-virgule)</option><option value="xlsx">Fichier Excel .xlsx</option></select><button id="btn" onclick="exporter()">Exporter</button><span id="st"></span></div>
</main>
<script>
setInterval(()=>fetch('/api/ping').catch(()=>{}),5000);fetch('/api/ping');addEventListener('pagehide',()=>navigator.sendBeacon('/api/bye','{}'));
const $=s=>document.querySelector(s);
let info=null, table=null;

async function j(url,opt){const r=await fetch(url,opt);const d=await r.json();if(d.error)throw new Error(d.error);return d}

async function boot(){
  info=await j('/api/info');
  $('#dirs').innerHTML=Object.entries(info.directions).map(([k,d])=>
    `<div class="chip${k===info.direction?' on':''}" data-k="${k}"><b>${d.label}</b><small>${d.hint}</small></div>`).join('');
  document.querySelectorAll('#dirs .chip').forEach(c=>c.onclick=()=>setDirection(c.dataset.k));
  $('#datasets').innerHTML=Object.entries(info.presets).map(([k,p])=>
    `<div class="chip${k===info.preset?' on':''}" data-k="${k}"><b>${p.label}</b><small>${p.hint}</small></div>`).join('');
  document.querySelectorAll('#datasets .chip').forEach(c=>c.onclick=()=>setPreset(c.dataset.k));
  applyDirection();
  dbScan();
  fetch('/api/update').then(r=>r.json()).then(u=>{
    if(u.available)$('#upd').style.display='block',$('#upd').innerHTML='Une nouvelle version est disponible ('+u.latest+'). <a href="'+u.url+'">La télécharger</a>';
  }).catch(()=>{});
}

function applyDirection(){
  const back = info.direction==='schoolbot_proeco';
  document.querySelectorAll('#dirs .chip').forEach(c=>c.classList.toggle('on',c.dataset.k===info.direction));
  $('#btn').textContent = back ? 'Exporter pour ProEco' : 'Exporter pour SchoolBot';
  if(!table) $('#filemsg').textContent = back
    ? "Déposez la liste exportée depuis SchoolBot. Formats acceptés : .csv, .tsv, .xlsx."
    : "Formats acceptés : .csv, .tsv, .xlsx. Un fichier .xls doit d'abord être enregistré en .xlsx ou en .csv.";
}

async function setDirection(k){
  info.direction=k;
  fetch('/api/direction',{method:'POST',body:JSON.stringify({direction:k})}).catch(()=>{});
  applyDirection();
  if(table) check();
}

async function setPreset(k){
  info.preset=k;
  fetch('/api/preset',{method:'POST',body:JSON.stringify({preset:k})}).catch(()=>{});
  if(table){
    table.preset=k;
    table.mapping=await j('/api/guess',{method:'POST',body:JSON.stringify({preset:k})}).then(d=>d.mapping);
  }
  document.querySelectorAll('#datasets .chip').forEach(c=>c.classList.toggle('on',c.dataset.k===k));
  render();
}

$('#file').addEventListener('change',async e=>{
  const f=e.target.files[0]; if(!f) return;
  $('#filemsg').textContent='Lecture de '+f.name+'…';
  try{
    const r=await fetch('/api/file',{method:'POST',headers:{'X-File-Name':encodeURIComponent(f.name),'Content-Type':'application/octet-stream'},body:f});
    const d=await r.json();
    if(d.error) throw new Error(d.error);
    table=d; render();
    $('#filemsg').textContent='Fichier lu : '+d.name+' ('+d.rows+' lignes).';
  }catch(err){
    table=null; $('#mappanel').hidden=true; $('#checkpanel').hidden=true; $('#exportrow').hidden=true;
    $('#filemsg').textContent=err.message;
  }
});

const esc=t=>String(t==null?'':t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

async function dbScan(){
  try{
    const d=await j('/api/proeco/scan');
    const bases=d.folders.flatMap(f=>f.bases);
    $('#dblist').innerHTML=bases.map(b=>`<option value="${esc(b.dsn)}">`).join('');
    if(bases.length && !$('#dbdsn').value){const e=bases.find(b=>b.name.toUpperCase()==='ETUD.FDB')||bases[0];$('#dbdsn').value=e.dsn;}
    let m = d.folders.length ? 'ProEco trouvé dans '+d.folders.map(f=>f.path).join(', ')+' ('+bases.length+' base'+(bases.length>1?'s':'')+').' : "ProEco n'a pas été trouvé automatiquement sur ce PC : indiquez l'adresse de la base.";
    if(!d.client) m+=" La bibliothèque Firebird de ProEco est absente de ce PC : lancez le relais sur un poste où ProEco fonctionne.";
    $('#dbmsg').textContent=m;
  }catch(e){ $('#dbmsg').textContent=e.message; }
}

function showTables(d){
  $('#dbbody').innerHTML=d.tables.map(t=>`<tr><td><b>${esc(t.name)}</b></td><td>${t.columns}</td><td>${t.rows==null?'?':t.rows}</td><td><button class="g" data-t="${esc(t.name)}">Lire</button></td></tr>`).join('');
  document.querySelectorAll('#dbbody button').forEach(x=>x.onclick=()=>dbRead(x.dataset.t));
  $('#dbtables').hidden=false;
}

async function demoStart(){
  try{
    const d=await j('/api/demo',{method:'POST',body:'{}'});
    $('#demobar').hidden=false;
    $('#dbmsg').textContent='Démonstration : '+d.school+', '+d.tables.length+' tables lues comme dans ProEco, sans rien y modifier.';
    showTables(d);
    if(info.direction!=='proeco_schoolbot') await setDirection('proeco_schoolbot');
    await dbRead('ETUD');
  }catch(e){ $('#dbmsg').textContent=e.message; }
}

async function demoStop(){
  await j('/api/demo',{method:'POST',body:JSON.stringify({off:true})});
  table=null;
  ['#demobar','#dbtables','#mappanel','#checkpanel','#exportrow'].forEach(s=>$(s).hidden=true);
  applyDirection(); dbScan();
}

async function dbConnect(){
  const b=$('#dbbtn'); b.disabled=true; $('#dbmsg').textContent='Connexion à ProEco…';
  try{
    const d=await j('/api/proeco/connect',{method:'POST',body:JSON.stringify({dsn:$('#dbdsn').value,licence:$('#dblic').value,password:$('#dbpwd').value})});
    $('#dbpwd').value='';
    $('#dbmsg').textContent='Connecté à '+d.dsn+' avec le compte '+d.user+' (lecture seule) : '+d.tables.length+' tables.';
    $('#demobar').hidden=true;
    showTables(d);
  }catch(e){ $('#dbmsg').textContent=e.message; }
  b.disabled=false;
}

async function dbRead(name){
  $('#filemsg').textContent='Lecture de la table '+name+'…';
  try{
    table=await j('/api/proeco/table',{method:'POST',body:JSON.stringify({table:name})});
    if(table.preset!==info.preset){info.preset=table.preset;document.querySelectorAll('#datasets .chip').forEach(c=>c.classList.toggle('on',c.dataset.k===info.preset));}
    render();
    $('#filemsg').textContent='Table lue dans ProEco : '+table.name+' ('+table.rows+' lignes).';
    $('#mappanel').scrollIntoView({behavior:'smooth'});
  }catch(e){ $('#filemsg').textContent=e.message; }
}

async function dbReport(){
  try{
    const d=await j('/api/proeco/report',{method:'POST',body:'{}'});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([d.text],{type:'text/plain;charset=utf-8'}));
    a.download=d.filename; a.click(); URL.revokeObjectURL(a.href);
  }catch(e){ $('#dbmsg').textContent=e.message; }
}

function roleOptions(sel){
  return Object.entries(info.roles).map(([k,v])=>`<option value="${k}"${k===sel?' selected':''}>${v}</option>`).join('');
}

function render(){
  if(!table) return;
  $('#mappanel').hidden=false; $('#checkpanel').hidden=false; $('#exportrow').hidden=false;
  $('#mapbody').innerHTML=table.headers.map((h,i)=>
    `<tr><td><b>${esc(h)}</b></td><td><select data-i="${i}">${roleOptions(table.mapping[i])}</select></td></tr>`).join('');
  document.querySelectorAll('#mapbody select').forEach(s=>s.onchange=()=>{table.mapping[+s.dataset.i]=s.value;check();});
  check();
}

function mapping(){return [...document.querySelectorAll('#mapbody select')].map(s=>s.value)}

async function check(){
  const c=await j('/api/check',{method:'POST',body:JSON.stringify({mapping:mapping()})});
  $('#stats').innerHTML=
    `<div class="stat"><b>${c.rows}</b><span>lignes lues</span></div>`+
    `<div class="stat"><b>${c.mapped}</b><span>colonnes importées</span></div>`+
    `<div class="stat"><b>${c.duplicates}</b><span>doublons</span></div>`+
    `<div class="stat"><b>${c.unused.length}</b><span>colonnes ignorées</span></div>`+
    (info.direction==='proeco_schoolbot'?`<div class="stat safe"><b>0</b><span>modification dans ProEco</span></div>`:'');
  const msgs=[];
  c.missing.forEach(m=>msgs.push(`${m.role} : ${m.count} ligne${m.count>1?'s':''} sans ${m.role.toLowerCase()} (${m.why}).`));
  if(c.duplicates) msgs.push(`${c.duplicates} ligne${c.duplicates>1?'s':''} en doublon.`);
  $('#errs').innerHTML=msgs.length?msgs.map(m=>`<li>${m}</li>`).join(''):'<li class="ok">Aucun problème détecté. Vous pouvez exporter.</li>';
}

async function exporter(){
  const b=$('#btn'); b.disabled=true; $('#st').textContent='Préparation…';
  try{
    const d=await j('/api/export',{method:'POST',body:JSON.stringify({mapping:mapping(),fmt:$('#fmt').value})});
    const blob = d.xlsx
      ? new Blob([Uint8Array.from(atob(d.xlsx),c=>c.charCodeAt(0))],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'})
      : new Blob([d.csv],{type:'text/csv;charset=utf-8'});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download=d.filename; a.click(); URL.revokeObjectURL(a.href);
    $('#st').textContent='Fichier téléchargé : '+d.filename;
  }catch(err){ $('#st').textContent=err.message; }
  b.disabled=false;
}

async function donate(){try{const r=await fetch('/api/donate',{method:'POST',body:'{}'});if(!r.ok)throw new Error();}catch(e){alert('La page de dons est accessible sur https://educlan.org/adhesion.')}}
async function schoolbot(){try{const r=await fetch('/api/schoolbot',{method:'POST',body:'{}'});if(!r.ok)throw new Error();}catch(e){alert('Le site est accessible sur https://schoolbot.be.')}}
boot();
</script>
"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj, code=200, ctype="application/json"):
        data = obj.encode() if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/ping":
            LIFE.update(last=time.time(), bye=0)
            return self.reply({"ok": True})
        if self.path == "/":
            return self.reply(PAGE, ctype="text/html")
        if self.path == "/api/info":
            return self.reply({"version": VERSION, "roles": ROLES,
                               "presets": {k: {"label": p["label"], "hint": p["hint"]} for k, p in PRESETS.items()},
                               "directions": {k: {"label": d["label"], "hint": d["hint"]} for k, d in DIRECTIONS.items()},
                               "preset": TABLE["preset"] or load_state().get("preset", "enseignants"),
                               "direction": TABLE["direction"]})
        if self.path == "/api/update":
            return self.reply(check_update())
        if self.path == "/api/proeco/scan":
            return self.reply({"folders": find_proeco(), "client": bool(find_client()),
                               "connected": bool(DB["con"]), "demo": DB["demo"]})
        self.reply({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            p = json.loads(raw or b"{}")
        except Exception:
            p = {}
        try:
            if self.path == "/api/bye":
                LIFE["bye"] = time.time()
                return self.reply({"ok": True})
            if self.path == "/api/donate":
                opened = webbrowser.open(DONATION_URL)
                return self.reply({"ok": opened}, 200 if opened else 500)
            if self.path == "/api/schoolbot":
                opened = webbrowser.open(SCHOOLBOT_URL)
                return self.reply({"ok": opened}, 200 if opened else 500)
            if self.path == "/api/file":
                if n > MAX_BYTES:
                    return self.reply({"error": "Fichier trop volumineux (limite 40 Mo)."}, 413)
                name = urllib.parse.unquote(self.headers.get("X-File-Name", "fichier"))
                headers, rows = read_table(raw, name)
                preset = TABLE["preset"] or load_state().get("preset", "enseignants")
                TABLE.update(name=name, headers=headers, rows=rows, preset=preset,
                             mapping=guess_roles(headers, preset))
                return self.reply({"name": name, "headers": headers, "rows": len(rows),
                                   "mapping": TABLE["mapping"], "preset": preset})
            if self.path == "/api/proeco/connect":
                return self.reply(db_connect(p.get("dsn"), p.get("licence"), p.get("password")))
            if self.path == "/api/demo":
                return self.reply(demo_stop() if p.get("off") else demo_start())
            if self.path == "/api/proeco/report":
                if not DB["tables"]:
                    return self.reply({"error": "Connectez-vous d'abord à la base ProEco."}, 400)
                return self.reply({"text": schema_report(DB["dsn"], DB["user"], DB["tables"]),
                                   "filename": "plan-base-proeco.txt"})
            if self.path == "/api/proeco/table":
                headers, rows = db_table(p.get("table"))
                name = "ProEco-%s" % p.get("table")
                preset = TABLE["preset"] or load_state().get("preset", "enseignants")
                if DB["demo"]:
                    name, preset = "Demonstration-%s" % p.get("table"), DEMO[p.get("table")]["preset"]
                TABLE.update(name=name, headers=headers, rows=rows, preset=preset,
                             mapping=guess_roles(headers, preset))
                return self.reply({"name": name, "headers": headers, "rows": len(rows),
                                   "mapping": TABLE["mapping"], "preset": preset})
            if self.path == "/api/direction":
                d = p.get("direction") if p.get("direction") in DIRECTIONS else TABLE["direction"]
                TABLE["direction"] = d
                save_state({"preset": TABLE["preset"], "direction": d})
                return self.reply({"direction": d})
            if self.path == "/api/preset":
                preset = p.get("preset") if p.get("preset") in PRESETS else TABLE["preset"]
                TABLE["preset"] = preset
                save_state({"preset": preset, "direction": TABLE["direction"]})
                return self.reply({"preset": preset})
            if self.path == "/api/guess":
                preset = p.get("preset") if p.get("preset") in PRESETS else TABLE["preset"]
                TABLE["preset"] = preset
                TABLE["mapping"] = guess_roles(TABLE["headers"], preset)
                return self.reply({"mapping": TABLE["mapping"]})
            if self.path == "/api/check":
                if not TABLE["rows"]:
                    return self.reply({"error": "Aucun fichier lu pour l'instant."}, 400)
                mapping = p.get("mapping") or TABLE["mapping"]
                return self.reply(check_table(TABLE["headers"], TABLE["rows"], mapping, TABLE["preset"]))
            if self.path == "/api/export":
                if not TABLE["rows"]:
                    return self.reply({"error": "Aucun fichier lu pour l'instant."}, 400)
                mapping = p.get("mapping") or TABLE["mapping"]
                base = re.sub(r"[^A-Za-z0-9.-]+", "_", os.path.splitext(TABLE["name"])[0]) or "export"
                if (p.get("fmt") or "csv") == "xlsx":
                    hdrs, out = build_rows(TABLE["headers"], TABLE["rows"], mapping, TABLE["preset"])
                    return self.reply({"xlsx": base64.b64encode(write_xlsx(hdrs, out)).decode(),
                                       "filename": "%s-%s.xlsx" % (base, TABLE["preset"]), "columns": hdrs})
                csv_text, order = build_csv(TABLE["headers"], TABLE["rows"], mapping, TABLE["preset"])
                return self.reply({"csv": csv_text, "filename": "%s-%s.csv" % (base, TABLE["preset"]),
                                   "columns": order})
        except Exception as e:
            return self.reply({"error": str(e)}, 500)
        self.reply({"error": "not found"}, 404)


LIFE = {"last": 0, "bye": 0}


def watchdog():
    """Arrête complètement le programme quand la fenêtre est fermée."""
    while True:
        time.sleep(3)
        now = time.time()
        if LIFE["bye"] and now - LIFE["bye"] > 8 and LIFE["last"] < LIFE["bye"]:
            os._exit(0)
        if LIFE["last"] and now - LIFE["last"] > 180:
            os._exit(0)


if __name__ == "__main__":
    URL = "http://127.0.0.1:%d" % PORT
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:  # déjà lancé : on rouvre simplement la fenêtre
        webbrowser.open(URL)
        sys.exit(0)
    st = load_state()
    TABLE["preset"] = st.get("preset", "enseignants")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    desktop_shortcut()
    print("SchoolBot Relais ProEco -> " + URL)
    try:
        import webview  # fenêtre propre à l'application (version .exe / .app)
        webview.create_window("SchoolBot Relais ProEco", URL, width=1100, height=820, min_size=(820, 560))
        webview.start()
        os._exit(0)
    except Exception:
        webbrowser.open(URL)
        threading.Thread(target=watchdog, daemon=True).start()
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass
