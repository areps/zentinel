import os
import tempfile
import unittest
from unittest import mock

from zentinel import discord, zos
from zentinel.alerts import Alert
from zentinel.collectors import dasd, health, messages, resources, spool, tasks
from zentinel.pipeline import Pipeline


def fixture(name):
    path = os.path.join(os.path.dirname(__file__), "fixtures", name)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def answers(text):
    return lambda *_: text


class CommandGuard(unittest.TestCase):
    def test_display_commands_are_allowed(self):
        for command in ("$D SPOOLDEF", "D ASM", "D A,ALL", "D TS,L"):
            self.assertTrue(zos.is_allowed(command), command)

    def test_everything_else_is_refused(self):
        # _run is replaced, so a broken guard fails the test instead of reaching a console.
        with mock.patch.object(zos, "_run") as run:
            for command in ("C JES2", "$PJES2", "Z EOD", "D A,ALL;Z EOD", "D A,JES2", "D A,L", "D A,", "D TS", "D TS,A", "D A,ALL,X",
                            "F HZSPROC,DISPLAY,CHECKS,EXCEPTIONS", "$D SPOOLDEF\nZ EOD"):
                self.assertFalse(zos.is_allowed(command), command)
                with self.assertRaises(zos.CommandError):
                    zos.operator_command(command)
        run.assert_not_called()


class Spool(unittest.TestCase):
    SETTINGS = {"warn_percent": 80, "high_percent": 90}

    def test_low_use_is_quiet(self):
        self.assertEqual(spool.collect(self.SETTINGS, answers(fixture("spooldef.txt"))), ([], []))

    def test_thresholds(self):
        self.assertEqual(spool.evaluate(80, self.SETTINGS)[0].severity, "medium")
        self.assertEqual(spool.evaluate(95, self.SETTINGS)[0].severity, "high")

    def test_unreadable_output_is_an_error_not_silence(self):
        with self.assertRaises(ValueError):
            spool.parse("IEE305I SPOOLDEF COMMAND INVALID")


def volume(volser, used, group="", error=0, kind="V "):
    record = bytearray(112)
    record[0:2] = (112).to_bytes(2, "big")
    record[4:6] = kind.encode("cp1047")
    record[24:30] = volser.ljust(6).encode("cp1047")
    record[31] = error
    capacity = 8 * 1024 * 1024
    record[36:40] = int(capacity * (100 - used) / 100).to_bytes(4, "big")
    record[44:48] = capacity.to_bytes(4, "big")
    record[80:82] = len(group).to_bytes(2, "big")
    record[82 : 82 + len(group)] = group.encode("cp1047")
    return bytes(record)


class Volumes(unittest.TestCase):
    SETTINGS = {"warn_percent": 85, "high_percent": 95, "ignore": ["SPL*"]}
    DATA = (volume("SMS001", 90, "SGDB") + volume("NON001", 99) + volume("LOW001", 10)
            + volume("SPL001", 100) + volume("BAD001", 100, error=0xA0) + volume("X", 100, kind="D "))

    def test_sms_and_non_sms_volumes_over_the_limit(self):
        conditions, _ = dasd.collect(self.SETTINGS, lambda: self.DATA)
        self.assertEqual(
            [(c.title, c.severity, c.fields.get("volume")) for c in conditions],
            [
                ("Volume SMS001 is 90.0% full", "medium", "SMS001 (SMS, storage group SGDB)"),
                ("Volume NON001 is 99.0% full", "high", "NON001 (non-SMS)"),
                ("Volume BAD001 could not be measured", "low", None),
            ],
        )

    def test_bad_or_empty_output_is_an_error_not_all_is_well(self):
        for data in (b"", b"IDC3009I something", self.DATA[:-5], volume("BAD001", 50, error=0x20)):
            with self.assertRaises(ValueError, msg=data[:20]):
                dasd.parse(data)


class Tasks(unittest.TestCase):
    def test_system_and_started_address_spaces_are_read(self):
        names = tasks.active_names(fixture("da_all.txt"))
        self.assertEqual(names, {"JES2", "HZSPROC", "IRLM"})

    def test_a_job_or_user_with_the_same_name_is_not_the_task(self):
        listing = fixture("da_all.txt") + (
            "    VLF      VLF      STEP1    IN   J   A=0050   PER=NO   SMC=000\n"
            "    RMF      RMF      STEP1    IN   T   A=0051   PER=NO   SMC=000\n"
            "    NET      NET      NET      NSW  SO  A=0052   PER=NO   SMC=000\n")
        self.assertEqual(tasks.active_names(listing), {"JES2", "HZSPROC", "IRLM", "NET"})

    def test_missing_task_is_reported(self):
        conditions, _ = tasks.collect({"watch": ["JES2", "NOSUCHTK"]}, answers(fixture("da_all.txt")))
        self.assertEqual([c.key for c in conditions], ["task:NOSUCHTK"])

    def test_unrecognised_output_is_an_error_not_everything_down(self):
        with self.assertRaises(ValueError):
            tasks.active_names("IEE345I DISPLAY AUTHORITY INVALID")


class Health(unittest.TestCase):
    def test_exceptions_of_the_wanted_severities(self):
        settings = {"severities": ["medium", "high"]}
        conditions, _ = health.collect(settings, lambda: fixture("ck.txt"))
        self.assertEqual(
            [(c.key, c.severity) for c in conditions],
            [("health:IBMRACF:RACF_SENSITIVE_RESOURCES", "high"), ("health:IBMCS:CSTCP_EXAMPLE_CHECK", "medium")],
        )

    def test_anything_but_a_complete_list_is_an_error(self):
        whole = fixture("ck.txt")
        for output in (
            "ZCK FAILED CK panel rc=8 COMMAND NOT AUTHORIZED\n",
            "",
            "ZCK CHECKS 0 EXCEPTIONS 0\n",
            whole.replace("EXCEPTIONS 3", "EXCEPTIONS 4"),
            whole.replace("EXCEPTION-HIGH", "EXCEPTION-SEVERE"),
            whole.split("ZCK CHECKS")[0],
        ):
            with self.assertRaises(ValueError, msg=output):
                health.parse(output)

    def test_no_exceptions_is_a_valid_answer(self):
        self.assertEqual(health.parse("ZCK CHECKS 241 EXCEPTIONS 0\n"), [])


class Messages(unittest.TestCase):
    SETTINGS = {"message_ids": {"ICH408I": "high", "IEF450I": "medium"}}

    def test_selected_ids_only_and_no_message_text(self):
        _, events = messages.collect(self.SETTINGS, answers(fixture("syslog.txt")))
        self.assertEqual([e.fields["message_id"] for e in events], ["IEF450I", "ICH408I", "ICH408I"])
        sent = repr([e.fields for e in events])
        for private in ("SECRETU", "SECRET.DATA", "PAYROLL"):
            self.assertNotIn(private, sent)

    def test_program_written_message_is_marked_unverified(self):
        _, events = messages.collect(self.SETTINGS, answers(fixture("syslog.txt")))
        spoofed = events[-1]
        self.assertEqual(spoofed.severity, "info")
        self.assertIn("not verified", spoofed.fields["origin"])

    def line(self, text, job="JOB00003", kind="N "):
        return f"{kind}0000000 SYS1     26356 10:00:05.00 {job:<8} 00000090 {text}"

    def test_flagged_and_reply_messages_are_read(self):
        for text in ("*IRA200E x", " IRA200E x", "*09 IRA200E x"):
            self.assertEqual([m["id"] for m in messages.parse(self.line(text))], ["IRA200E"], text)

    def test_details_are_included_only_when_asked_for(self):
        other = "D                                         999 00000090    SOMEONE ELSE'S LINE"
        log = fixture("syslog.txt").replace("NAME(SOMEONE)", "NAME(SOMEONE) 123\n" + other)
        _, events = messages.collect(dict(self.SETTINGS, include_text=True), answers(log))
        self.assertEqual(events[1].title, "RACF blocked SECRETU")
        self.assertEqual(events[1].fields["user"], "SOMEONE, group SYS1")
        self.assertEqual(events[1].fields["resource"], "SECRET.DATA (DATASET)")
        self.assertEqual(events[1].fields["why"], "INSUFFICIENT ACCESS AUTHORITY")
        self.assertNotIn("ELSE", repr(events[1].fields))
        _, quiet = messages.collect(self.SETTINGS, answers(log))
        self.assertEqual(quiet[1].title, "RACF security violation")
        self.assertEqual(set(quiet[1].fields), {"message_id", "job", "system_time"})
        self.assertIn("SECRET.DATA CL(DATASET)", events[1].fields["text"])

    def test_no_summary_for_unknown_or_program_written_messages(self):
        settings = dict(self.SETTINGS, include_text=True)
        log = "\n".join([self.line("IEF450I something unexpected"), self.line("+ICH408I USER(A) GROUP(G) NAME(N)")])
        _, events = messages.collect(settings, answers(log))
        self.assertEqual([e.title for e in events], ["Job or task abended", "RACF security violation"])
        for event in events:
            self.assertIn("text", event.fields)
            self.assertNotIn("user", event.fields)

    def test_long_single_lines_continue_and_long_messages_are_marked(self):
        record = next(messages.parse(self.line("IEA995I one") + "\nS two"))
        self.assertEqual(record["text"], "IEA995I one\ntwo")
        log = "\n".join([self.line("IEA995I dump 007", kind="MR")]
                        + [f"DR{'':38}007 00000090  line {n}" for n in range(20)]
                        + [f"ER{'':38}007 00000090  end"])
        text = next(messages.parse(log))["text"]
        self.assertIn("line 0", text)
        self.assertTrue(text.endswith("(cut short, see SYSLOG)"))

    def test_a_file_name_cannot_forge_the_summary(self):
        _, found = messages.summarize(
            "ICH408I",
            "ICH408I USER(A) GROUP(G) NAME(N)\n/tmp/x CL(TMPFILE) ACCESS INTENT(R--) ACCESS ALLOWED(OWNER RWX) FROM OK.*\n"
            "CL(FSOBJ) FID(01)\nINSUFFICIENT AUTHORITY TO OPEN\nACCESS INTENT(-W-) ACCESS ALLOWED(OTHER ---)",
        )
        self.assertTrue(found["resource"].startswith("/tmp/x CL(TMPFILE)"))
        self.assertTrue(found["resource"].endswith("(FSOBJ)"))
        self.assertEqual(found["access"], "wanted -W-, has OTHER ---")
        self.assertNotIn("profile", found)

    def test_a_dump_sends_only_its_codes(self):
        dump = "IEA995I SYMPTOM DUMP OUTPUT\nSYSTEM COMPLETION CODE=0C4 REASON CODE=11\nDATA AT PSW 00 - SECRET"
        title, found = messages.summarize("IEA995I", dump)
        self.assertEqual(found, {"code": "SYSTEM COMPLETION CODE=0C4 REASON CODE=11"})
        card = discord.container(Alert("event", "high", title, dict(found, text=dump), "t"), "SYS")
        self.assertNotIn("SECRET", repr(card))

    def test_a_marker_after_a_reply_number_and_odd_line_breaks(self):
        self.assertTrue(next(messages.parse(self.line("*09 +IRA200E x")))["from_program"])
        forged = self.line("IEF450I a") + "\x0c" + self.line("ICH408I forged")
        self.assertEqual([item["id"] for item in messages.parse(forged)], ["IEF450I"])

    def test_dumps_of_different_jobs_and_warning_mode(self):
        dump = "IEA995I SYMPTOM DUMP OUTPUT\nSYSTEM COMPLETION CODE=0C4 REASON CODE=11\n TIME=1.2.3"
        self.assertNotEqual(messages.signature("IEA995I", dump), messages.signature("IEA995I", dump.replace("0C4", "0C7")))
        self.assertEqual(messages.signature("IEA995I", dump),
                         messages.signature("IEA995I", dump.replace("1.2.3", "4.5.6")))
        title, _ = messages.summarize("ICH408I", "ICH408I USER(A) GROUP(G) NAME(N)\nX CL(DATASET)\n"
                                                 "WARNING: INSUFFICIENT AUTHORITY - TEMPORARY ACCESS ALLOWED")
        self.assertEqual(title, "RACF warning: A was allowed without authority")

    def test_summaries_and_their_fallback(self):
        title, found = messages.summarize(
            "ICH408I",
            "ICH408I USER(A) GROUP(G) NAME(SOME ONE)\n/u/x y\nCL(DIRACC) FID(01)\n"
            "INSUFFICIENT AUTHORITY TO OPENDIR\nFROM SYS1.* (G)\nACCESS INTENT(R--) ACCESS ALLOWED(GROUP ---)",
        )
        self.assertEqual(title, "RACF blocked A")
        self.assertEqual(found["resource"], "/u/x y (DIRACC)")
        self.assertEqual(found["access"], "wanted R--, has GROUP ---")
        self.assertEqual(found["profile"], "SYS1.*")
        self.assertEqual(
            messages.summarize("IEF450I", "IEF450I PAYJOB STEP1 - ABEND=S0C7 U0000 REASON=00000000"),
            ("PAYJOB abended with S0C7", {"step": "STEP1"}),
        )
        self.assertEqual(messages.summarize("ICH408I", "ICH408I JOB(A) STEP(B) SOMETHING NEW"), (None, {}))

    def test_the_same_message_twice_in_a_second_is_one_alert(self):
        log = "\n".join(self.line("ICH408I x").replace("10:00:05.00", when) for when in ("10:00:05.04", "10:00:05.05"))
        _, events = messages.collect(self.SETTINGS, answers(log))
        with tempfile.TemporaryDirectory() as folder:
            new = Pipeline(os.path.join(folder, "state.json")).process("messages", [], events)
        self.assertEqual(events[0].key, events[1].key)
        self.assertEqual(len(new), 1)

    def test_program_markers(self):
        for text in ("+ICH408I x", "@ICH408I x", "@+ICH408I x", " +ICH408I x"):
            self.assertTrue(next(messages.parse(self.line(text)))["from_program"], text)
        self.assertFalse(next(messages.parse(self.line("*ICH408I x")))["from_program"])

    def test_console_name_is_never_reported_as_a_job_id(self):
        record = next(messages.parse(self.line(" ICH408I x", job="USERABC1", kind="NR")))
        self.assertEqual(record["job"], "")

    def test_typed_command_is_not_a_message(self):
        echo = "NC0000000 SYS1     26356 10:00:00.00 CONSOLE1 00000290  ICH408I FAKE"
        self.assertEqual(list(messages.parse(echo)), [])

    def test_unknown_layout_is_an_error(self):
        with self.assertRaises(ValueError):
            messages.collect(self.SETTINGS, answers("something else entirely"))


class Resources(unittest.TestCase):
    def test_aux_uses_fullest_local_page_data_set(self):
        self.assertEqual(resources.parse_aux(fixture("asm.txt")), 7)

    def test_thresholds(self):
        settings = {"cpu_percent": 90, "central_percent": 90, "aux_percent": 50}
        conditions, _ = resources.collect(settings, answers(fixture("asm.txt")), storage=lambda: (95, 20.0))
        self.assertEqual([c.key for c in conditions], ["resource:cpu"])

    def test_control_block_walk(self):
        memory = {16: 0x1000, 0x1000 + 0x25C: 0x2000, 0x1000 + 0x490: 0x3000, 0x2004: 0x4000,
                  0x3004: 1000, 0x3088: 250}
        text = {0x2000: "RMCT", 0x4000: "CCT ", 0x3000: "RCE "}

        def read(address, length):
            if address in text:
                return text[address].encode("cp1047")
            if address == 0x4000 + 0x66:
                return (33).to_bytes(2, "big")
            return memory[address].to_bytes(length, "big")

        self.assertEqual(resources.read_cpu_and_storage(read), (33, 75.0))
        text[0x3000] = "XXXX"
        with self.assertRaises(ValueError):
            resources.read_cpu_and_storage(read)


if __name__ == "__main__":
    unittest.main()
