#!/usr/bin/env python3
import contextlib
import importlib.util
import io
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parent / "configure-syncthing.py"

BASE_V2_CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<configuration version="51">
    <folder id="default" label="Default Folder" path="/home/boris/Sync" type="sendreceive" rescanIntervalS="3600" fsWatcherEnabled="true" fsWatcherDelayS="10" fsWatcherTimeoutS="0" ignorePerms="false" autoNormalize="true">
        <device id="LOCAL-DEVICE-ID" introducedBy="">
            <encryptionPassword></encryptionPassword>
        </device>
    </folder>
    <device id="LOCAL-DEVICE-ID" name="desktop" compression="metadata" introducer="false" skipIntroductionRemovals="false" introducedBy="">
        <address>dynamic</address>
        <paused>false</paused>
        <autoAcceptFolders>false</autoAcceptFolders>
    </device>
    <device id="OTHER-DEVICE-ID" name="other" compression="metadata" introducer="false" skipIntroductionRemovals="false" introducedBy="">
        <address>tcp://192.168.50.99:22000</address>
    </device>
    <gui enabled="true" tls="false" sendBasicAuthPrompt="false">
        <address>0.0.0.0:8384</address>
        <apikey>super-secret-api-key</apikey>
        <theme>default</theme>
    </gui>
    <options>
        <listenAddress>default</listenAddress>
        <globalAnnounceEnabled>true</globalAnnounceEnabled>
        <localAnnounceEnabled>true</localAnnounceEnabled>
        <relaysEnabled>true</relaysEnabled>
        <natEnabled>true</natEnabled>
        <urAccepted>0</urAccepted>
        <crashReportingEnabled>true</crashReportingEnabled>
        <startBrowser>true</startBrowser>
    </options>
    <defaults>
        <folder id="" label="" path="~" type="sendreceive" rescanIntervalS="3600"/>
    </defaults>
</configuration>
"""

VALID_NAS_ID = "AAAAAAA-BBBBBBB-CCCCCCC-DDDDDDD-EEEEEEE-FFFFFFF-GGGGGGG-HHHHHHH"
VALID_LOCAL_ID = "LOCAL-DEVICE-ID"
VALID_NAS_ADDR = "tcp://192.168.50.42:22000"
VALID_FOLDER_ID = "photos"
VALID_FOLDER_LABEL = "Photos"
VALID_LOCAL_PATH = "/media/boris/DataDrive/Photos"


def run_cli(*args, cwd=None, env=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env=env,
    )


def load_module():
    spec = importlib.util.spec_from_file_location("configure_syncthing", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestConfigureSyncthing(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.config_path = Path(self.tmpdir.name) / "config.xml"

    def write_config(self, content=BASE_V2_CONFIG, mode=0o644):
        self.config_path.write_text(content, encoding="utf-8")
        os.chmod(self.config_path, mode)

    def base_args(self, **overrides):
        params = {
            "--config": str(self.config_path),
            "--nas-device-id": VALID_NAS_ID,
            "--nas-address": VALID_NAS_ADDR,
            "--folder-id": VALID_FOLDER_ID,
            "--folder-label": VALID_FOLDER_LABEL,
            "--local-path": VALID_LOCAL_PATH,
            "--local-device-id": VALID_LOCAL_ID,
            "--folder-type": "sendreceive",
        }
        for key, value in overrides.items():
            if value is None:
                params.pop(key, None)
            else:
                params[key] = value
        args = []
        for k, v in params.items():
            args.extend([k, v])
        return args

    # ── Validation tests ──────────────────────────────────────────────────

    def test_validate_accepts_valid_inputs(self):
        for folder_type in ("sendreceive", "sendonly", "receiveonly"):
            with self.subTest(folder_type=folder_type):
                res = run_cli(
                    "--validate",
                    "--nas-device-id", VALID_NAS_ID,
                    "--nas-address", VALID_NAS_ADDR,
                    "--folder-id", VALID_FOLDER_ID,
                    "--folder-label", VALID_FOLDER_LABEL,
                    "--local-path", VALID_LOCAL_PATH,
                    "--folder-type", folder_type,
                )
                self.assertEqual(res.returncode, 0, msg=res.stderr)

    def test_validate_rejects_missing_and_empty_required_values(self):
        required_flags = {
            "--nas-device-id": "syncthing_nas_device_id",
            "--nas-address": "syncthing_nas_address",
            "--folder-id": "syncthing_folder_id",
            "--local-path": "syncthing_local_path",
        }
        for flag, expected_name in required_flags.items():
            with self.subTest(missing=flag):
                args = [
                    "--validate",
                    "--nas-device-id", VALID_NAS_ID,
                    "--nas-address", VALID_NAS_ADDR,
                    "--folder-id", VALID_FOLDER_ID,
                    "--folder-label", VALID_FOLDER_LABEL,
                    "--local-path", VALID_LOCAL_PATH,
                ]
                idx = args.index(flag)
                del args[idx : idx + 2]
                res = run_cli(*args)
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(expected_name, res.stderr)

            with self.subTest(empty=flag):
                args = [
                    "--validate",
                    "--nas-device-id", VALID_NAS_ID,
                    "--nas-address", VALID_NAS_ADDR,
                    "--folder-id", VALID_FOLDER_ID,
                    "--folder-label", VALID_FOLDER_LABEL,
                    "--local-path", VALID_LOCAL_PATH,
                ]
                idx = args.index(flag)
                args[idx + 1] = "   "
                res = run_cli(*args)
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(expected_name, res.stderr)

    def test_validate_rejects_placeholder_nas_device_id(self):
        for value in (
            "REPLACE_WITH_NAS_DEVICE_ID",
            "  REPLACE_WITH_NAS_DEVICE_ID  ",
            "replace_with_nas_device_id",
            "  Replace_With_Nas_Device_Id  ",
        ):
            with self.subTest(value=value):
                res = run_cli(
                    "--validate",
                    "--nas-device-id", value,
                    "--nas-address", VALID_NAS_ADDR,
                    "--folder-id", VALID_FOLDER_ID,
                    "--folder-label", VALID_FOLDER_LABEL,
                    "--local-path", VALID_LOCAL_PATH,
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("REPLACE_WITH_NAS_DEVICE_ID", res.stderr.upper())

    def test_validate_rejects_empty_folder_label_when_supplied(self):
        for label in ("", "   "):
            with self.subTest(label=label):
                res = run_cli(
                    "--validate",
                    "--nas-device-id", VALID_NAS_ID,
                    "--nas-address", VALID_NAS_ADDR,
                    "--folder-id", VALID_FOLDER_ID,
                    "--folder-label", label,
                    "--local-path", VALID_LOCAL_PATH,
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("syncthing_folder_label", res.stderr)

    def test_validate_rejects_invalid_folder_type(self):
        for bad_type in ("", "   ", "sendonlyreceive", "readwrite"):
            with self.subTest(folder_type=bad_type):
                res = run_cli(
                    "--validate",
                    "--nas-device-id", VALID_NAS_ID,
                    "--nas-address", VALID_NAS_ADDR,
                    "--folder-id", VALID_FOLDER_ID,
                    "--folder-label", VALID_FOLDER_LABEL,
                    "--local-path", VALID_LOCAL_PATH,
                    "--folder-type", bad_type,
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("folder", res.stderr.lower())

    def test_apply_requires_config_and_local_device_id(self):
        for flag in ("--config", "--local-device-id"):
            with self.subTest(missing=flag):
                res = run_cli(*self.base_args(**{flag: None}))
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(flag, res.stderr)
            with self.subTest(whitespace=flag):
                res = run_cli(*self.base_args(**{flag: "   "}))
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(flag, res.stderr)

    def test_apply_and_dry_run_reject_self_pairing(self):
        self.write_config()
        for extra in ((), ("--dry-run",)):
            for nas_id in (VALID_LOCAL_ID, VALID_LOCAL_ID.lower()):
                with self.subTest(extra=extra, nas_id=nas_id):
                    res = run_cli(
                        *extra,
                        *self.base_args(**{"--nas-device-id": nas_id}),
                    )
                    self.assertNotEqual(res.returncode, 0)
                    self.assertIn("device", res.stderr.lower())

    # ── Dry-run tests ─────────────────────────────────────────────────────

    def test_dry_run_reports_changed_and_does_not_write(self):
        self.write_config()
        before = self.config_path.read_text(encoding="utf-8")
        before_mode = stat.S_IMODE(self.config_path.stat().st_mode)

        res = run_cli("--dry-run", *self.base_args())
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")
        self.assertEqual(self.config_path.read_text(encoding="utf-8"), before)
        self.assertEqual(stat.S_IMODE(self.config_path.stat().st_mode), before_mode)

    def test_dry_run_reports_unchanged_after_apply(self):
        self.write_config()
        apply_res = run_cli(*self.base_args())
        self.assertEqual(apply_res.returncode, 0, msg=apply_res.stderr)
        self.assertEqual(apply_res.stdout.strip(), "CHANGED")

        after_apply = self.config_path.read_text(encoding="utf-8")
        dry_res = run_cli("--dry-run", *self.base_args())
        self.assertEqual(dry_res.returncode, 0, msg=dry_res.stderr)
        self.assertEqual(dry_res.stdout.strip(), "UNCHANGED")
        self.assertEqual(self.config_path.read_text(encoding="utf-8"), after_apply)

    # ── Mutation, LAN-only, GUI, preservation tests ───────────────────────

    def test_fresh_v2_config_mutation_and_enforcements(self):
        self.write_config()
        res = run_cli(*self.base_args(**{"--folder-type": "sendonly"}))
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")

        root = ET.parse(self.config_path).getroot()
        self.assertEqual(root.get("version"), "51")

        # NAS device configured with static address
        nas_dev = root.find(f"./device[@id='{VALID_NAS_ID}']")
        self.assertIsNotNone(nas_dev)
        addrs = [a.text for a in nas_dev.findall("address")]
        self.assertEqual(addrs, [VALID_NAS_ADDR])

        # Folder configured with required attributes and device refs
        folder = root.find(f"./folder[@id='{VALID_FOLDER_ID}']")
        self.assertIsNotNone(folder)
        self.assertEqual(folder.get("label"), VALID_FOLDER_LABEL)
        self.assertEqual(folder.get("path"), VALID_LOCAL_PATH)
        self.assertEqual(folder.get("type"), "sendonly")
        self.assertEqual(folder.get("ignorePerms"), "true")
        folder_dev_ids = {d.get("id") for d in folder.findall("device")}
        self.assertEqual(folder_dev_ids, {VALID_LOCAL_ID, VALID_NAS_ID})

        # Loopback GUI enforced while preserving unrelated GUI children/attrs
        gui = root.find("gui")
        self.assertIsNotNone(gui)
        self.assertEqual(gui.get("enabled"), "true")
        self.assertEqual(gui.findtext("address"), "127.0.0.1:8384")
        self.assertEqual(gui.findtext("apikey"), "super-secret-api-key")
        self.assertEqual(gui.findtext("theme"), "default")

        # LAN-only options enforced while preserving unrelated options
        options = root.find("options")
        self.assertIsNotNone(options)
        expected_options = {
            "globalAnnounceEnabled": "false",
            "localAnnounceEnabled": "false",
            "relaysEnabled": "false",
            "natEnabled": "false",
            "urAccepted": "-1",
            "crashReportingEnabled": "false",
        }
        for tag, expected in expected_options.items():
            self.assertEqual(options.findtext(tag), expected, msg=f"option {tag}")
        self.assertEqual(options.findtext("listenAddress"), "default")
        self.assertEqual(options.findtext("startBrowser"), "true")

        # Unrelated devices, folders, and root elements preserved
        self.assertIsNotNone(root.find("./device[@id='LOCAL-DEVICE-ID']"))
        self.assertIsNotNone(root.find("./device[@id='OTHER-DEVICE-ID']"))
        other_folder = root.find("./folder[@id='default']")
        self.assertIsNotNone(other_folder)
        self.assertEqual(other_folder.get("ignorePerms"), "false")
        self.assertEqual(other_folder.get("path"), "/home/boris/Sync")
        self.assertIsNotNone(root.find("defaults"))

    def test_missing_gui_and_options_sections_are_created(self):
        minimal = '<configuration version="51"></configuration>\n'
        self.write_config(minimal)
        res = run_cli(*self.base_args())
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")

        root = ET.parse(self.config_path).getroot()
        self.assertEqual(root.findtext("./gui/address"), "127.0.0.1:8384")
        self.assertEqual(root.findtext("./options/globalAnnounceEnabled"), "false")
        self.assertEqual(root.findtext("./options/localAnnounceEnabled"), "false")
        self.assertEqual(root.findtext("./options/relaysEnabled"), "false")
        self.assertEqual(root.findtext("./options/natEnabled"), "false")
        self.assertEqual(root.findtext("./options/urAccepted"), "-1")
        self.assertEqual(root.findtext("./options/crashReportingEnabled"), "false")

    def test_folder_type_toggle_sendonly_and_sendreceive(self):
        self.write_config()
        res1 = run_cli(*self.base_args(**{"--folder-type": "sendonly"}))
        self.assertEqual(res1.returncode, 0, msg=res1.stderr)
        self.assertEqual(res1.stdout.strip(), "CHANGED")
        self.assertEqual(
            ET.parse(self.config_path).getroot().find(f"./folder[@id='{VALID_FOLDER_ID}']").get("type"),
            "sendonly",
        )

        res2 = run_cli(*self.base_args(**{"--folder-type": "sendreceive"}))
        self.assertEqual(res2.returncode, 0, msg=res2.stderr)
        self.assertEqual(res2.stdout.strip(), "CHANGED")
        self.assertEqual(
            ET.parse(self.config_path).getroot().find(f"./folder[@id='{VALID_FOLDER_ID}']").get("type"),
            "sendreceive",
        )

        res3 = run_cli(*self.base_args(**{"--folder-type": "sendonly"}))
        self.assertEqual(res3.returncode, 0, msg=res3.stderr)
        self.assertEqual(res3.stdout.strip(), "CHANGED")
        self.assertEqual(
            ET.parse(self.config_path).getroot().find(f"./folder[@id='{VALID_FOLDER_ID}']").get("type"),
            "sendonly",
        )

    def test_existing_folder_attributes_and_multiple_nas_addresses_updated(self):
        existing = f"""<?xml version="1.0" encoding="utf-8"?>
<configuration version="51">
    <device id="{VALID_NAS_ID}" name="NAS">
        <address>dynamic</address>
        <address>tcp://10.0.0.1:22000</address>
    </device>
    <folder id="{VALID_FOLDER_ID}" label="Wrong" path="/wrong/path" type="receiveonly" ignorePerms="false" autoNormalize="true">
        <device id="{VALID_LOCAL_ID}" introducedBy=""/>
    </folder>
</configuration>
"""
        self.write_config(existing)
        res = run_cli(*self.base_args(**{"--folder-type": "sendreceive"}))
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")

        root = ET.parse(self.config_path).getroot()
        nas_addrs = [a.text for a in root.findall(f"./device[@id='{VALID_NAS_ID}']/address")]
        self.assertEqual(nas_addrs, [VALID_NAS_ADDR])

        folder = root.find(f"./folder[@id='{VALID_FOLDER_ID}']")
        self.assertEqual(folder.get("label"), VALID_FOLDER_LABEL)
        self.assertEqual(folder.get("path"), VALID_LOCAL_PATH)
        self.assertEqual(folder.get("type"), "sendreceive")
        self.assertEqual(folder.get("ignorePerms"), "true")
        self.assertEqual(
            {d.get("id") for d in folder.findall("device")},
            {VALID_LOCAL_ID, VALID_NAS_ID},
        )

    def test_missing_gui_address_and_option_tags_are_created(self):
        partial = """<?xml version="1.0" encoding="utf-8"?>
<configuration version="51">
    <gui enabled="true" tls="false">
        <apikey>keep-me</apikey>
    </gui>
    <options>
        <listenAddress>default</listenAddress>
    </options>
</configuration>
"""
        self.write_config(partial)
        res = run_cli(*self.base_args())
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")

        root = ET.parse(self.config_path).getroot()
        self.assertEqual(root.findtext("./gui/address"), "127.0.0.1:8384")
        self.assertEqual(root.findtext("./gui/apikey"), "keep-me")
        self.assertEqual(root.findtext("./options/listenAddress"), "default")
        self.assertEqual(root.findtext("./options/globalAnnounceEnabled"), "false")
        self.assertEqual(root.findtext("./options/localAnnounceEnabled"), "false")
        self.assertEqual(root.findtext("./options/relaysEnabled"), "false")
        self.assertEqual(root.findtext("./options/natEnabled"), "false")
        self.assertEqual(root.findtext("./options/urAccepted"), "-1")
        self.assertEqual(root.findtext("./options/crashReportingEnabled"), "false")

    def test_equivalent_folder_path_is_unchanged(self):
        fake_home = Path(self.tmpdir.name) / "home"
        photo_dir = fake_home / "Photos"
        photo_dir.mkdir(parents=True)
        env = {**os.environ, "HOME": str(fake_home)}

        self.write_config()
        res_init = run_cli(*self.base_args(**{"--local-path": str(photo_dir)}), env=env)
        self.assertEqual(res_init.returncode, 0, msg=res_init.stderr)
        self.assertEqual(res_init.stdout.strip(), "CHANGED")
        before_stat = self.config_path.stat()
        before_text = self.config_path.read_text(encoding="utf-8")

        for equiv in (f"{photo_dir}/", "~/Photos"):
            with self.subTest(local_path=equiv):
                res = run_cli(*self.base_args(**{"--local-path": equiv}), env=env)
                self.assertEqual(res.returncode, 0, msg=res.stderr)
                self.assertEqual(res.stdout.strip(), "UNCHANGED")
                after_stat = self.config_path.stat()
                self.assertEqual((after_stat.st_ino, after_stat.st_mtime_ns), (before_stat.st_ino, before_stat.st_mtime_ns))
                self.assertEqual(self.config_path.read_text(encoding="utf-8"), before_text)

        different_dir = fake_home / "OtherPhotos"
        res_diff = run_cli(*self.base_args(**{"--local-path": str(different_dir)}), env=env)
        self.assertEqual(res_diff.returncode, 0, msg=res_diff.stderr)
        self.assertEqual(res_diff.stdout.strip(), "CHANGED")
        folder = ET.parse(self.config_path).getroot().find(f"./folder[@id='{VALID_FOLDER_ID}']")
        self.assertEqual(folder.get("path"), str(different_dir))

    def test_existing_folder_missing_local_device_preserves_encryption_password(self):
        existing = f"""<?xml version="1.0" encoding="utf-8"?>
<configuration version="51">
    <device id="{VALID_NAS_ID}" name="NAS">
        <address>{VALID_NAS_ADDR}</address>
    </device>
    <folder id="{VALID_FOLDER_ID}" label="{VALID_FOLDER_LABEL}" path="{VALID_LOCAL_PATH}" type="sendreceive" ignorePerms="true" autoNormalize="true">
        <device id="{VALID_NAS_ID}" introducedBy="">
            <encryptionPassword>keep-secret</encryptionPassword>
        </device>
    </folder>
</configuration>
"""
        self.write_config(existing)
        res = run_cli(*self.base_args())
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")

        folder = ET.parse(self.config_path).getroot().find(f"./folder[@id='{VALID_FOLDER_ID}']")
        self.assertEqual(
            {d.get("id") for d in folder.findall("device")},
            {VALID_LOCAL_ID, VALID_NAS_ID},
        )
        nas_ref = folder.find(f"./device[@id='{VALID_NAS_ID}']")
        self.assertEqual(nas_ref.findtext("encryptionPassword"), "keep-secret")

    def test_idempotency_second_run_prints_unchanged(self):
        self.write_config()
        res1 = run_cli(*self.base_args())
        self.assertEqual(res1.returncode, 0, msg=res1.stderr)
        self.assertEqual(res1.stdout.strip(), "CHANGED")
        st1 = self.config_path.stat()

        res2 = run_cli(*self.base_args())
        self.assertEqual(res2.returncode, 0, msg=res2.stderr)
        self.assertEqual(res2.stdout.strip(), "UNCHANGED")
        st2 = self.config_path.stat()
        self.assertEqual((st2.st_ino, st2.st_mtime_ns), (st1.st_ino, st1.st_mtime_ns))

    def test_folder_label_defaults_to_folder_id_when_omitted(self):
        self.write_config()
        res = run_cli(*self.base_args(**{"--folder-label": None}))
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        folder = ET.parse(self.config_path).getroot().find(f"./folder[@id='{VALID_FOLDER_ID}']")
        self.assertEqual(folder.get("label"), VALID_FOLDER_ID)

    def test_single_field_drift_reports_changed_and_persists(self):
        self.write_config()
        init = run_cli(*self.base_args())
        self.assertEqual(init.returncode, 0, msg=init.stderr)
        converged = self.config_path.read_text(encoding="utf-8")

        cases = [
            (
                "ignorePerms",
                lambda r: r.find(f"./folder[@id='{VALID_FOLDER_ID}']").set("ignorePerms", "false"),
                lambda r: self.assertEqual(
                    r.find(f"./folder[@id='{VALID_FOLDER_ID}']").get("ignorePerms"), "true"
                ),
            ),
            (
                "label",
                lambda r: r.find(f"./folder[@id='{VALID_FOLDER_ID}']").set("label", "WrongLabel"),
                lambda r: self.assertEqual(
                    r.find(f"./folder[@id='{VALID_FOLDER_ID}']").get("label"), VALID_FOLDER_LABEL
                ),
            ),
            (
                "path",
                lambda r: r.find(f"./folder[@id='{VALID_FOLDER_ID}']").set("path", "/tmp/wrong"),
                lambda r: self.assertEqual(
                    r.find(f"./folder[@id='{VALID_FOLDER_ID}']").get("path"), VALID_LOCAL_PATH
                ),
            ),
            (
                "nas_address",
                lambda r: setattr(
                    r.find(f"./device[@id='{VALID_NAS_ID}']/address"), "text", "dynamic"
                ),
                lambda r: self.assertEqual(
                    [a.text for a in r.findall(f"./device[@id='{VALID_NAS_ID}']/address")],
                    [VALID_NAS_ADDR],
                ),
            ),
            (
                "gui_address",
                lambda r: setattr(r.find("./gui/address"), "text", "0.0.0.0:8384"),
                lambda r: self.assertEqual(r.findtext("./gui/address"), "127.0.0.1:8384"),
            ),
            (
                "missing_nas_device_on_folder",
                lambda r: r.find(f"./folder[@id='{VALID_FOLDER_ID}']").remove(
                    r.find(f"./folder[@id='{VALID_FOLDER_ID}']/device[@id='{VALID_NAS_ID}']")
                ),
                lambda r: self.assertIn(
                    VALID_NAS_ID,
                    {
                        d.get("id")
                        for d in r.findall(f"./folder[@id='{VALID_FOLDER_ID}']/device")
                    },
                ),
            ),
        ]

        lan_drifts = {
            "globalAnnounceEnabled": ("true", "false"),
            "localAnnounceEnabled": ("true", "false"),
            "relaysEnabled": ("true", "false"),
            "natEnabled": ("true", "false"),
            "urAccepted": ("1", "-1"),
            "crashReportingEnabled": ("true", "false"),
        }
        for tag, (bad_val, good_val) in lan_drifts.items():
            cases.append(
                (
                    f"option_{tag}",
                    lambda r, t=tag, v=bad_val: setattr(r.find(f"./options/{t}"), "text", v),
                    lambda r, t=tag, v=good_val: self.assertEqual(r.findtext(f"./options/{t}"), v),
                )
            )

        for name, mutate, check in cases:
            with self.subTest(field=name):
                root = ET.fromstring(converged)
                mutate(root)
                self.config_path.write_text(
                    ET.tostring(root, encoding="unicode"), encoding="utf-8"
                )
                res = run_cli(*self.base_args())
                self.assertEqual(res.returncode, 0, msg=res.stderr)
                self.assertEqual(res.stdout.strip(), "CHANGED")
                updated = ET.parse(self.config_path).getroot()
                check(updated)

    def test_duplicate_gui_address_and_lan_options_collapse_to_single_element(self):
        self.write_config()
        init = run_cli(*self.base_args())
        self.assertEqual(init.returncode, 0, msg=init.stderr)

        tree = ET.parse(self.config_path)
        root = tree.getroot()
        gui = root.find("gui")
        dup_addr = ET.SubElement(gui, "address")
        dup_addr.text = "0.0.0.0:8384"
        options = root.find("options")
        dup_relay = ET.SubElement(options, "relaysEnabled")
        dup_relay.text = "true"
        tree.write(self.config_path, encoding="utf-8", xml_declaration=True)

        res = run_cli(*self.base_args())
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")

        updated = ET.parse(self.config_path).getroot()
        self.assertEqual(
            [a.text for a in updated.findall("./gui/address")],
            ["127.0.0.1:8384"],
        )
        self.assertEqual(
            [e.text for e in updated.findall("./options/relaysEnabled")],
            ["false"],
        )

        res2 = run_cli(*self.base_args())
        self.assertEqual(res2.returncode, 0, msg=res2.stderr)
        self.assertEqual(res2.stdout.strip(), "UNCHANGED")

    def test_duplicate_top_level_elements_exit_nonzero_and_preserve_original(self):
        dup_cases = [
            ("gui", '<gui enabled="true"><address>0.0.0.0:8384</address></gui>'),
            ("options", "<options><relaysEnabled>true</relaysEnabled></options>"),
            (
                "nas_device",
                f'<device id="{VALID_NAS_ID}" name="NAS-dup"><address>dynamic</address></device>',
            ),
            (
                "folder",
                f'<folder id="{VALID_FOLDER_ID}" label="Dup" path="/tmp/dup" type="sendreceive"/>',
            ),
        ]
        self.write_config()
        init = run_cli(*self.base_args())
        self.assertEqual(init.returncode, 0, msg=init.stderr)
        converged = self.config_path.read_text(encoding="utf-8")

        for name, snippet in dup_cases:
            with self.subTest(duplicate=name):
                mutated = converged.replace("</configuration>", f"    {snippet}\n</configuration>")
                self.write_config(mutated)
                res = run_cli(*self.base_args())
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("duplicate", res.stderr.lower())
                self.assertEqual(self.config_path.read_text(encoding="utf-8"), mutated)

    def test_atomic_write_updates_symlink_target_and_preserves_symlink(self):
        real_path = Path(self.tmpdir.name) / "real-config.xml"
        link_path = Path(self.tmpdir.name) / "config.xml"
        real_path.write_text(BASE_V2_CONFIG, encoding="utf-8")
        os.chmod(real_path, 0o644)
        os.symlink(real_path, link_path)

        res = run_cli(*self.base_args(**{"--config": str(link_path)}))
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")
        self.assertTrue(os.path.islink(link_path))
        self.assertEqual(os.path.realpath(link_path), os.path.realpath(real_path))
        self.assertEqual(stat.S_IMODE(real_path.stat().st_mode), 0o600)
        root = ET.parse(real_path).getroot()
        self.assertEqual(root.findtext("./gui/address"), "127.0.0.1:8384")

    # ── Atomic write & error handling tests ───────────────────────────────

    def test_atomic_write_sets_0600_mode_and_leaves_no_temp_files(self):
        self.write_config(mode=0o644)
        res = run_cli(*self.base_args())
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(stat.S_IMODE(self.config_path.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in Path(self.tmpdir.name).iterdir()), ["config.xml"])

    def test_missing_config_file_exits_nonzero(self):
        res = run_cli(*self.base_args())
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not found", res.stderr.lower())

    def test_malformed_xml_exits_nonzero_and_preserves_original(self):
        bad_xml = "<configuration><unclosed>"
        self.write_config(bad_xml)
        res = run_cli(*self.base_args())
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("xml", res.stderr.lower())
        self.assertEqual(self.config_path.read_text(encoding="utf-8"), bad_xml)

    def test_atomic_write_failure_cleans_up_temp_file_and_preserves_original(self):
        self.write_config(mode=0o644)
        original = self.config_path.read_text(encoding="utf-8")
        mod = load_module()
        with mock.patch("os.replace", side_effect=OSError("simulated replace failure")):
            with self.assertRaises(OSError):
                mod.atomic_write_xml(ET.ElementTree(ET.fromstring(BASE_V2_CONFIG)), str(self.config_path))
        self.assertEqual(self.config_path.read_text(encoding="utf-8"), original)
        self.assertEqual(sorted(p.name for p in Path(self.tmpdir.name).iterdir()), ["config.xml"])

    def test_cli_relative_config_path_writes_0600_without_temp_files(self):
        self.write_config(mode=0o644)
        res = run_cli(*self.base_args(**{"--config": "config.xml"}), cwd=self.tmpdir.name)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertEqual(res.stdout.strip(), "CHANGED")
        self.assertEqual(stat.S_IMODE(self.config_path.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in Path(self.tmpdir.name).iterdir()), ["config.xml"])

    def test_main_handles_write_failure_with_exit_code_1(self):
        self.write_config(mode=0o644)
        original = self.config_path.read_text(encoding="utf-8")
        mod = load_module()
        stderr = io.StringIO()
        with mock.patch.object(mod, "atomic_write_xml", side_effect=OSError("disk full")):
            with contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as ctx:
                    mod.main(self.base_args())
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("Error writing XML", stderr.getvalue())
        self.assertEqual(self.config_path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
