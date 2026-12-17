"""Run with: python3 -m unittest discover -s tests -v."""
import importlib.util
import inspect
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "public/schoolbot-relais-proeco.py"


def load_app():
    spec = importlib.util.spec_from_file_location("relais_test", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RelaisProEcoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def test_embedded_javascript_parses_after_python_string_decoding(self):
        script = self.app.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "relais.js"
            path.write_text(script, encoding="utf-8")
            result = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_relay_never_touches_a_mailbox(self):
        """Le relais est un programme séparé : aucune lecture de mail, aucune autorisation Microsoft."""
        source = SOURCE.read_text(encoding="utf-8")
        for forbidden in ("imaplib", "smtplib", "graph.microsoft.com", "login.microsoftonline.com",
                          "MS_CLIENT_ID", "Mail.ReadWrite"):
            self.assertNotIn(forbidden, source, forbidden)

    def test_the_relay_runs_on_its_own_port(self):
        mail = (ROOT / "public/schoolbot-mail.py").read_text(encoding="utf-8")
        self.assertNotEqual(self.app.PORT, int(mail.split("URL = \"http://127.0.0.1:")[1][:4]))
        self.assertNotIn(".mailpilot", self.app.APP_DIR)

    def test_an_uploaded_file_is_read_through_the_server(self):
        """Régression vérifiée : le corps de la requête ne doit être lu qu'une seule fois."""
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer

        srv = ThreadingHTTPServer(("127.0.0.1", 0), self.app.H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            body = "Nom;Prénom\nDupont;Marie\n".encode("cp1252")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("POST", "/api/file", body=body,
                         headers={"Content-Length": str(len(body)), "X-File-Name": "attributions.csv"})
            res = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(res["headers"], ["Nom", "Prénom"])
        self.assertEqual(res["mapping"], ["nom", "prenom"])
        self.assertEqual(res["rows"], 1)

    def test_csv_with_accents_and_semicolons_is_read_and_recognised(self):
        raw = "Nom;Prénom;Classe\nDupont;Marie;5B\nMartin;Paul;6A\n".encode("cp1252")
        headers, rows = self.app.read_table(raw, "attributions.csv")
        self.assertEqual(headers, ["Nom", "Prénom", "Classe"])
        self.assertEqual(rows[0], ["Dupont", "Marie", "5B"])
        self.assertEqual(self.app.guess_roles(headers, "enseignants"), ["nom", "prenom", "classe"])

    def test_xlsx_written_by_the_relay_is_read_back_unchanged(self):
        headers = ["Nom", "Prénom", "Classe"]
        rows = [["Dupont", "Marie", "5B"], ["Martin", "Paul", "6A"]]
        back_headers, back_rows = self.app.read_xlsx(self.app.write_xlsx(headers, rows))
        self.assertEqual(back_headers, headers)
        self.assertEqual(back_rows, rows)

    def test_legacy_xls_is_refused_with_a_clear_instruction(self):
        raw = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 200
        with self.assertRaises(ValueError) as ctx:
            self.app.read_table(raw, "ancien.xls")
        message = str(ctx.exception)
        self.assertIn(".xlsx", message)
        self.assertIn(".csv", message)

    def test_export_uses_semicolons_and_a_byte_order_mark(self):
        headers = ["Nom", "Prénom", "Classe", "Remarques"]
        rows = [["Dupont", "Marie", "5B", "titulaire"], ["Martin", "Paul", "6A", ""]]
        mapping = ["nom", "prenom", "classe", "ignore"]
        text, order = self.app.build_csv(headers, rows, mapping, "enseignants")
        self.assertTrue(text.startswith("\ufeff"))
        self.assertEqual(text.lstrip("\ufeff").splitlines()[0], "Nom;Prénom;Classe")
        self.assertEqual(order, ["Nom", "Prénom", "Classe"])
        self.assertIn("Dupont;Marie;5B", text)
        self.assertNotIn("Remarques", text)

    def test_a_missing_required_column_is_reported(self):
        headers = ["Nom", "Prénom"]
        rows = [["Dupont", "Marie"], ["Martin", "Paul"]]
        check = self.app.check_table(headers, rows, ["nom", "prenom"], "eleves")
        self.assertEqual(check["rows"], 2)
        self.assertEqual([m["role"] for m in check["missing"]], ["Classe"])
        self.assertEqual(check["missing"][0]["why"], "colonne absente")

    def test_empty_values_and_duplicates_are_counted(self):
        headers = ["Nom", "Prénom", "Classe"]
        rows = [["Dupont", "Marie", "5B"], ["Dupont", "Marie", "5B"], ["", "Paul", "6A"]]
        check = self.app.check_table(headers, rows, ["nom", "prenom", "classe"], "enseignants")
        self.assertEqual(check["duplicates"], 1)
        self.assertEqual(check["missing"], [{"role": "Nom", "count": 1, "why": "valeur vide"}])

    def test_schoolbot_button_opens_the_fixed_site_in_the_browser(self):
        self.assertEqual(self.app.SCHOOLBOT_URL, "https://schoolbot.be")
        script = self.app.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        self.assertIn('onclick="schoolbot()"', self.app.PAGE)
        self.assertIn("fetch('/api/schoolbot'", script)
        handler = inspect.getsource(self.app.H.do_POST)
        self.assertRegex(handler, r'"/api/schoolbot"[\s\S]{0,160}webbrowser\.open\(SCHOOLBOT_URL\)')

    def test_both_directions_are_offered(self):
        self.assertEqual(sorted(self.app.DIRECTIONS), ["proeco_schoolbot", "schoolbot_proeco"])
        info = self.app.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        self.assertIn("info.directions", info)
        self.assertIn("/api/direction", info)

    # ----- Lecture directe de la base ProEco (Firebird) -----
    def test_the_proeco_database_is_only_opened_read_only(self):
        """Le relais ne doit jamais pouvoir modifier ProEco : transaction lecture seule, compte L."""
        self.assertIn(8, self.app.TPB_READ_ONLY)      # isc_tpb_read
        self.assertNotIn(9, self.app.TPB_READ_ONLY)   # isc_tpb_write
        self.assertEqual(self.app.proeco_user("1008"), "IDD1008L")
        self.assertEqual(self.app.proeco_user(" n° 1008 "), "IDD1008L")
        source = SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("proeco_user(licence, True)", source)
        self.assertNotIn("write=True", source)

    def test_a_licence_number_is_required(self):
        with self.assertRaises(ValueError):
            self.app.proeco_user("")

    def test_serveur_txt_gives_the_database_address(self):
        text = "# commentaire\r\n#   Host=IGNORE\r\nHost=SERVEUR\r\nDirPrinc=C:\\ProEco\\\r\n"
        self.assertEqual(self.app.parse_serveur_txt(text), {"host": "SERVEUR", "dirprinc": "C:\\ProEco\\"})
        self.assertEqual(self.app.make_dsn("SERVEUR", "C:/ProEco/DataFB/ETUD.FDB"), "SERVEUR:C:/ProEco/DataFB/ETUD.FDB")
        self.assertEqual(self.app.make_dsn("localhost", "C:/ProEco/DataFB/ETUD.FDB"), "C:/ProEco/DataFB/ETUD.FDB")

    def test_a_proeco_folder_is_recognised_with_its_databases(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / "DataFB").mkdir()
            (root / "DataFB" / "ETUD.FDB").write_bytes(b"")
            (root / "Serveur.txt").write_text("Host=SRV\n", encoding="latin-1")
            found = self.app.find_proeco(str(root))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["host"], "SRV")
        self.assertEqual([b["name"] for b in found[0]["bases"]], ["ETUD.FDB"])
        self.assertTrue(found[0]["bases"][0]["dsn"].startswith("SRV:"))

    def test_only_tables_from_the_database_plan_can_be_read(self):
        class Fake:
            def query(self, sql, limit=0):
                return ["NOM"], [[sql]]
        self.app.DB.update(con=Fake(), tables=[{"name": "ETUD", "rows": 1, "columns": [
            {"name": "NOM", "type": "texte (40)"}, {"name": "PHOTO", "type": "document ou image"}]}])
        try:
            self.assertEqual(self.app.db_table("ETUD")[1], [['SELECT "NOM" FROM "ETUD"']])
            with self.assertRaises(ValueError):
                self.app.db_table('ETUD"; DROP TABLE ETUD; --')
        finally:
            self.app.DB.update(con=None, tables=[])

    def test_the_database_plan_carries_no_personal_data(self):
        tables = [{"name": "ETUD", "rows": 2, "columns": [{"name": "NOM", "type": "texte (40)"}]}]
        report = self.app.schema_report("SRV:C:/ProEco/DataFB/ETUD.FDB", "IDD1008L", tables)
        self.assertIn("[ETUD] 2 ligne(s)", report)
        self.assertIn("NOM : texte (40)", report)
        self.assertNotIn("SRV", report)  # ni le nom du serveur, ni le chemin complet

    @unittest.skipUnless(os.environ.get("RELAIS_FBCLIENT") and os.environ.get("RELAIS_FBTEST_DB"),
                         "base Firebird d'essai non disponible")
    def test_a_real_firebird_database_is_read_and_cannot_be_written(self):
        con = self.app.Firebird(os.environ["RELAIS_FBTEST_DB"], "SYSDBA", "masterkey")
        try:
            names, rows = con.query("SELECT MATRIC, NOM, PRENOM, DATENAISS, MOYENNE FROM ETUD ORDER BY MATRIC")
            self.assertEqual(names, ["MATRIC", "NOM", "PRENOM", "DATENAISS", "MOYENNE"])
            self.assertEqual(rows[0], ["1001", "Dupont", "Jérôme", "2012-03-04", "14.50"])
            plan = {t["name"]: t for t in self.app.db_schema(con)}
            self.assertEqual(plan["ETUD"]["rows"], 2)
            self.assertIn("ADRESSES", plan)
            with self.assertRaises(RuntimeError) as refused:
                con.query("INSERT INTO ETUD (MATRIC) VALUES (5)")
            self.assertIn("read-only", str(refused.exception))
        finally:
            con.close()


    def test_demo_school_reads_like_proeco_without_any_access_code(self):
        """En démonstration, une école inventée se lit sans base, sans licence et sans mot de passe."""
        app = self.app
        try:
            started = app.demo_start()
            self.assertIsNone(app.DB["con"])
            self.assertEqual({t["name"] for t in started["tables"]}, {"ETUD", "PERSONNEL", "CLASSES"})
            for name, table in app.DEMO.items():
                headers, rows = app.db_table(name)
                mapping = app.guess_roles(headers, table["preset"])
                self.assertNotIn("ignore", mapping, name)
                report = app.check_table(headers, rows, mapping, table["preset"])
                self.assertEqual(report["rows"], len(table["rows"]))
                self.assertEqual(report["duplicates"], 0)
                self.assertEqual(report["missing"], [])
        finally:
            app.demo_stop()
        self.assertFalse(app.DB["demo"])
        with self.assertRaises(RuntimeError):
            app.db_table("ETUD")

    def test_page_states_that_proeco_stays_the_official_tool(self):
        self.assertIn("ProEco n'est jamais modifié", self.app.PAGE)
        self.assertIn("continuent de partir de ProEco", self.app.PAGE)
        self.assertIn("modification dans ProEco", self.app.PAGE)


if __name__ == "__main__":
    unittest.main()
