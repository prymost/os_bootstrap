#!/usr/bin/env python3
"""Configure Syncthing v2 device, folder, GUI, and LAN-only settings in config.xml."""

import argparse
import os
import sys
import tempfile
import xml.etree.ElementTree as ET

PLACEHOLDER_NAS_DEVICE_ID = "REPLACE_WITH_NAS_DEVICE_ID"
ALLOWED_FOLDER_TYPES = ("sendreceive", "sendonly", "receiveonly")
LOOPBACK_GUI_ADDRESS = "127.0.0.1:8384"
LAN_ONLY_OPTIONS = {
    "globalAnnounceEnabled": "false",
    "localAnnounceEnabled": "false",
    "relaysEnabled": "false",
    "natEnabled": "false",
    "urAccepted": "-1",
    "crashReportingEnabled": "false",
}


def validate_args(args):
    errors = []

    nas_device_id = (args.nas_device_id or "").strip()
    nas_address = (args.nas_address or "").strip()
    folder_id = (args.folder_id or "").strip()
    local_path = (args.local_path or "").strip()
    folder_type = (args.folder_type if args.folder_type is not None else "sendreceive").strip()

    if not nas_device_id:
        errors.append("Missing or empty 'syncthing_nas_device_id'")
    elif nas_device_id.upper() == PLACEHOLDER_NAS_DEVICE_ID:
        errors.append(
            f"'syncthing_nas_device_id' is still set to placeholder '{PLACEHOLDER_NAS_DEVICE_ID}'"
        )

    if not nas_address:
        errors.append("Missing or empty 'syncthing_nas_address'")

    if not folder_id:
        errors.append("Missing or empty 'syncthing_folder_id'")

    if args.folder_label is not None and not args.folder_label.strip():
        errors.append("Empty 'syncthing_folder_label'")

    if not local_path:
        errors.append("Missing or empty 'syncthing_local_path'")

    if folder_type not in ALLOWED_FOLDER_TYPES:
        allowed = ", ".join(ALLOWED_FOLDER_TYPES)
        errors.append(
            f"Invalid 'syncthing_folder_type' ({folder_type!r}); expected one of: {allowed}"
        )

    if not args.validate:
        local_device_id = (args.local_device_id or "").strip()
        if not (args.config or "").strip():
            errors.append("Missing or empty --config argument")
        if not local_device_id:
            errors.append("Missing or empty --local-device-id argument")
        elif nas_device_id and nas_device_id.upper() == local_device_id.upper():
            errors.append(
                "'syncthing_nas_device_id' must not match local device ID (cannot pair device with itself)"
            )

    return errors


def atomic_write_xml(tree, config_path):
    """Write XML tree atomically to config_path with 0600 permissions."""
    abs_path = os.path.realpath(config_path)
    target_dir = os.path.dirname(abs_path)
    ET.indent(tree, space="    ", level=0)

    fd, tmp_path = tempfile.mkstemp(prefix=".config.xml.tmp.", dir=target_dir)
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            os.fchmod(tmp_file.fileno(), 0o600)
            tree.write(tmp_file, encoding="utf-8", xml_declaration=True)
            tmp_file.write(b"\n")
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, abs_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def ensure_single_text(parent, tag, value):
    """Ensure parent has exactly one direct child <tag> with text equal to value."""
    elems = parent.findall(tag)
    if len(elems) == 1 and elems[0].text == value:
        return False
    for elem in list(elems):
        parent.remove(elem)
    elem = ET.SubElement(parent, tag)
    elem.text = value
    return True


def apply_config(
    tree,
    *,
    nas_device_id,
    nas_address,
    folder_id,
    folder_label,
    local_path,
    local_device_id,
    folder_type,
):
    """Mutate Syncthing v2 config XML tree in place. Return True if anything changed."""
    root = tree.getroot()
    changed = False

    # Reject ambiguous duplicate top-level blocks that Go's encoding/xml may shadow
    matching_nas_devices = [d for d in root.findall("device") if d.get("id") == nas_device_id]
    if len(matching_nas_devices) > 1:
        raise ValueError(
            f"Duplicate <device id='{nas_device_id}'> elements found in config.xml ({len(matching_nas_devices)})"
        )
    matching_folders = [f for f in root.findall("folder") if f.get("id") == folder_id]
    if len(matching_folders) > 1:
        raise ValueError(
            f"Duplicate <folder id='{folder_id}'> elements found in config.xml ({len(matching_folders)})"
        )
    matching_guis = root.findall("gui")
    if len(matching_guis) > 1:
        raise ValueError(
            f"Duplicate <gui> elements found in config.xml ({len(matching_guis)})"
        )
    matching_options = root.findall("options")
    if len(matching_options) > 1:
        raise ValueError(
            f"Duplicate <options> elements found in config.xml ({len(matching_options)})"
        )

    # 1. Ensure NAS device exists with explicit static address
    nas_device = matching_nas_devices[0] if matching_nas_devices else None

    if nas_device is None:
        nas_device = ET.SubElement(
            root,
            "device",
            {
                "id": nas_device_id,
                "name": "NAS",
                "compression": "metadata",
                "introducer": "false",
                "skipIntroductionRemovals": "false",
                "introducedBy": "",
            },
        )
        changed = True

    if ensure_single_text(nas_device, "address", nas_address):
        changed = True

    # 2. Ensure sync folder is configured with required attributes
    folder = matching_folders[0] if matching_folders else None

    if folder is None:
        folder = ET.SubElement(
            root,
            "folder",
            {
                "id": folder_id,
                "label": folder_label,
                "path": local_path,
                "type": folder_type,
                "rescanIntervalS": "3600",
                "ignorePerms": "true",
                "autoNormalize": "true",
            },
        )
        changed = True
    else:
        expanded_local_path = os.path.abspath(os.path.expanduser(local_path))
        existing_path = os.path.abspath(os.path.expanduser(folder.get("path", "")))
        if existing_path != expanded_local_path:
            folder.set("path", local_path)
            changed = True
        if folder.get("label") != folder_label:
            folder.set("label", folder_label)
            changed = True
        if folder.get("type") != folder_type:
            folder.set("type", folder_type)
            changed = True
        if folder.get("ignorePerms") != "true":
            folder.set("ignorePerms", "true")
            changed = True

    # 3. Ensure both local and NAS devices are attached to the folder
    folder_devices = {d.get("id") for d in folder.findall("device")}
    for device_id in (local_device_id, nas_device_id):
        if device_id not in folder_devices:
            ET.SubElement(
                folder,
                "device",
                {
                    "id": device_id,
                    "introducedBy": "",
                },
            )
            changed = True

    # 4. Enforce loopback GUI address
    gui = matching_guis[0] if matching_guis else None
    if gui is None:
        gui = ET.SubElement(root, "gui", {"enabled": "true", "tls": "false"})
        changed = True

    if ensure_single_text(gui, "address", LOOPBACK_GUI_ADDRESS):
        changed = True

    # 5. Enforce LAN-only options
    options = matching_options[0] if matching_options else None
    if options is None:
        options = ET.SubElement(root, "options")
        changed = True

    for tag, expected in LAN_ONLY_OPTIONS.items():
        if ensure_single_text(options, tag, expected):
            changed = True

    return changed


def build_parser():
    parser = argparse.ArgumentParser(
        description="Configure Syncthing v2 device, folder, GUI, and LAN-only settings in config.xml"
    )
    parser.add_argument("--config", help="Path to Syncthing config.xml")
    parser.add_argument("--nas-device-id", help="Device ID of the remote NAS")
    parser.add_argument(
        "--nas-address",
        help="Explicit static address of the remote NAS (e.g. tcp://192.168.50.42:22000)",
    )
    parser.add_argument("--folder-id", help="Folder ID of the sync folder")
    parser.add_argument(
        "--folder-label",
        help="Display label of the sync folder (defaults to --folder-id when omitted)",
    )
    parser.add_argument("--local-path", help="Local directory path for syncing")
    parser.add_argument("--local-device-id", help="Local Syncthing device ID")
    parser.add_argument(
        "--folder-type",
        default="sendreceive",
        help="Syncthing folder type (sendreceive, sendonly, receiveonly)",
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Validate inputs only and exit",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report CHANGED or UNCHANGED without modifying config.xml",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    errors = validate_args(args)
    if errors:
        print("\n[ERROR] Syncthing configuration failed validation:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        print(
            "\nPlease update the 'syncthing_*' variables in 'ansible/vars/default.yml' "
            "or pass valid '-e' overrides to proceed.",
            file=sys.stderr,
        )
        sys.exit(1)

    if args.validate:
        print("Validation successful.")
        sys.exit(0)

    config_path = args.config.strip()
    nas_device_id = args.nas_device_id.strip()
    nas_address = args.nas_address.strip()
    folder_id = args.folder_id.strip()
    folder_label = (
        args.folder_label.strip() if args.folder_label is not None else folder_id
    )
    local_path = args.local_path.strip()
    local_device_id = args.local_device_id.strip()
    folder_type = args.folder_type.strip()

    if not os.path.exists(config_path):
        print(f"Error: Config file not found at {config_path}", file=sys.stderr)
        sys.exit(1)

    try:
        tree = ET.parse(config_path)
    except Exception as exc:
        print(f"Error parsing XML: {exc}", file=sys.stderr)
        sys.exit(1)

    try:
        changed = apply_config(
            tree,
            nas_device_id=nas_device_id,
            nas_address=nas_address,
            folder_id=folder_id,
            folder_label=folder_label,
            local_path=local_path,
            local_device_id=local_device_id,
            folder_type=folder_type,
        )
    except ValueError as exc:
        print(f"Error validating XML structure: {exc}", file=sys.stderr)
        sys.exit(1)

    if not changed:
        print("UNCHANGED")
        return

    if args.dry_run:
        print("CHANGED")
        return

    try:
        atomic_write_xml(tree, config_path)
    except Exception as exc:
        print(f"Error writing XML: {exc}", file=sys.stderr)
        sys.exit(1)

    print("CHANGED")


if __name__ == "__main__":
    main()
