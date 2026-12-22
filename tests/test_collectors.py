import os
import unittest
from unittest import mock

from zentinel import zos
from zentinel.collectors import health, messages, resources, spool, tasks


def fixture(name):
    path = os.path.join(os.path.dirname(__file__), "fixtures", name)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def answers(text):
    return lambda *_: text


class CommandGuard(unittest.TestCase):
    def test_display_commands_are_allowed(self):
        for command in ("$D SPOOLDEF", "D ASM", "D A,ALL"):
            self.assertTrue(zos.is_allowed(command), command)

    def test_everything_else_is_refused(self):
        # _run is replaced, so a broken guard fails the test instead of reaching a console.
        with mock.patch.object(zos, "_run") as run:
            for command in ("C JES2", "$PJES2", "Z EOD", "D A,ALL;Z EOD", "D A,JES2", "D A,L", "D A,", "D A,ALL,X",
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


class Tasks(unittest.TestCase):
    def test_system_and_started_address_spaces_are_read(self):
        names = tasks.active_names(fixture("da_all.txt"))
        self.assertEqual(names, {"JES2", "HZSPROC", "IRLM"})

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
