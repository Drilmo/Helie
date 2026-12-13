# Copies of the tools inside install-coordinator.sh.
#   python3 mirror.py check <folder>            : compares each copy in the installer with the file of the folder
#   python3 mirror.py sync <folder> f1.py ...   : copies these files of the folder into their block (which must exist)
# A copy is a « tool <path> <<'__END__' » heredoc; i18n.sh is the I18N_SH block, read by the installer before anything
# else (« IFS= read -r -d '' I18N_SH <<'__SH__' »).
import re
import sys

NAMES = {'"$KB_BIN"': "kb", '"$FRONT_SH"': "front.sh"}
FILES = ["front.py", "ui.py", "planning.py", "webpush.py", "customview.py", "memfile.py", "planmcp.py",
         "accounts.py", "stats.py", "codestats.py", "autoswitch.py", "i18n.py", "locales/fr.json", "locales/es.json"]
for f in FILES:
    NAMES['"$FRONT_BIN_DIR/%s"' % f] = f
SH_HEAD = "IFS= read -r -d '' I18N_SH <<'__SH__' || true"


def blocks(lines):
    for i, l in enumerate(lines):
        m = re.match(r"^tool (\S+) <<'__END__'$", l)
        if m and m.group(1) in NAMES:
            yield NAMES[m.group(1)], i, lines.index("__END__", i + 1)
        elif l == SH_HEAD:
            yield "i18n.sh", i, lines.index("__SH__", i + 1)


def main():
    mode, d = sys.argv[1], sys.argv[2].rstrip("/")
    inst = d + "/install-coordinator.sh"
    lines = open(inst, encoding="utf-8").read().split("\n")
    if mode == "check":
        ok = True
        for name, i, j in blocks(lines):
            body = "\n".join(lines[i + 1:j]) + "\n"
            disk = open("%s/%s" % (d, name), encoding="utf-8").read()
            same = body == disk
            ok &= same and "@@" not in body
            print("%-15s line %-6d %s%s" % (name, i + 1, "identical" if same else "DIFFERENT",
                                            "  (@@ pattern present!)" if "@@" in body else ""))
        sys.exit(0 if ok else 1)
    if mode == "sync":
        for name in sys.argv[3:]:
            disk = open("%s/%s" % (d, name), encoding="utf-8").read()
            if not disk.endswith("\n"):
                sys.exit("%s does not end with a newline" % name)
            body = disk[:-1].split("\n")
            if "__END__" in body or "__SH__" in body:
                sys.exit("%s contains an __END__ or __SH__ line" % name)
            if "@@" in disk:
                sys.exit("%s contains the @@ pattern" % name)
            found = [(i, j) for n, i, j in blocks(lines) if n == name]
            if len(found) != 1:
                sys.exit("block of %s missing or duplicated" % name)
            i, j = found[0]
            lines = lines[:i + 1] + body + lines[j:]
            print("%s copied" % name)
        with open(inst, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return
    sys.exit("unknown mode")


main()
