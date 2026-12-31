"""test/host/test_docs.py  |  Keep the reading paths through Core usable.

Check the relative Markdown links and heading fragments used in this
repository. No network or guest required. See ../../docs/tools/build.md.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

import os
from pathlib import Path
import re
import unittest
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]


def prose(text, *, keep_code=False):
    """Only rendered text can introduce a link or heading."""
    fence = None
    for line in re.sub(r"<!--.*?-->", "", text, flags=re.S).splitlines():
        if fence:
            if line.strip() == fence:
                fence = None
        elif marker := re.match(r"^ {0,3}(\x60{3,}|~{3,})", line):
            fence = marker[1]
        else:
            yield line if keep_code else re.sub(r"(\x60+).*?\1", "", line)


def headings(page):
    text = '\n'.join(prose(page.read_text(), keep_code=True))
    for title in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE):
        yield re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")


def files_under(root):
    # Skip the local toolchain and generated files before descending.
    for directory, folders, files in os.walk(root):
        folders[:] = [name for name in folders if not name.startswith(".")]
        for name in files:
            yield Path(directory) / name


def local_links(page, text, *, ownership=False):
    # Preserve the ordinary check for image targets as well.
    label = r"(?<!!)\[[^\]\n]*\]" if ownership else r"\]"
    inline = re.findall(label + r"\(\s*<?([^)\s>]+)>?(?:\s+[^)]*)?\)", text)
    references = [] if ownership else re.findall(r"(?m)^ {0,3}\[[^\]]+\]:\s*<?([^\s>]+)", text)
    for link in inline + references:
        url = urlsplit(link)
        if not url.scheme and not url.netloc:
            target = (page.resolve().parent / unquote(url.path)).resolve() if url.path else page.resolve()
            yield target, unquote(url.fragment)


def check_ownership(root):
    page = root / "docs/CONTEXT-MAP.md"
    source = {".c", ".h", ".s", ".S", ".m", ".py"}
    components = {p.relative_to(root).parts[0] for p in files_under(root)
                  if p.parent != root and p.suffix in source}
    # A later walkthrough can mention a component without saying who owns it.
    heading = "## Where code belongs"
    lines = []
    inside = False
    for line in prose(page.read_text()):
        if line.startswith(("# ", "## ")):
            inside = line.rstrip() == heading
        elif inside:
            lines.append(line)
    owners = {target.relative_to(root).parts[0] for target, _ in local_links(page, "\n".join(lines), ownership=True)
              if target.is_relative_to(root) and target.is_file()}
    missing = sorted(components - owners)
    if missing:
        raise AssertionError(f"Missing {', '.join(missing)} in CONTEXT-MAP.md under {heading}")


GUIDES = tuple(f"{name}/docs/README.md" for name in
               ("hal", "microkernel", "executive", "drivers", "monitor", "tui")) + (
    "docs/CONTEXT-MAP.md", "docs/GLOSSARY-MAP.md", "docs/agents/AGENTS.md",
    "docs/tools/README.md", "docs/tools/build.md", "docs/tools/qemu.md",
    "docs/test/regression.md", "docs/test/guest-programs.md", "hal/docs/uefi.md",
    "monitor/docs/serial-protocol.md",
)


def check_guides(root, required=GUIDES):
    pending = [root / "docs/README.md"]
    reached = set()
    while pending:
        page = pending.pop()
        if page in reached or not page.is_file():
            continue
        reached.add(page)
        text = "\n".join(prose(page.read_text()))
        for target, _ in local_links(page, text, ownership=True):
            if target.suffix == ".md" and target.is_relative_to(root):
                pending.append(target)
    guides = {page for page in files_under(root) if page.suffix.lower() in (".md", ".markdown")
              and "docs" in page.relative_to(root).parts[:-1]}
    guides.update(root / path for path in required)
    missing = sorted(str(page.relative_to(root)) for page in guides - reached)
    if missing:
        raise AssertionError("Unreachable from docs/README.md: " + ", ".join(missing))


def check_links(root):
    failures = []
    for page in files_under(root):
        if page.suffix.lower() not in {".md", ".markdown", ".rst", ".txt"}:
            continue
        if (page == root / "AGENTS.md" and page.is_symlink()
                and page.resolve() == root / "docs/agents/AGENTS.md" and page.is_file()):
            continue  # Check the canonical copy once, relative to its own directory.
        if "docs" not in page.relative_to(root).parts[:-1]:
            failures.append(f"{page.relative_to(root)} is outside docs/")
            continue
        if (page.name.lower() == "readme.md" and page != root / "docs/README.md"
                and str(page.relative_to(root)) not in GUIDES):
            failures.append(f"Duplicate index {page.relative_to(root)}")
        for target, fragment in local_links(page, "\n".join(prose(page.read_text()))):
            if (not target.is_relative_to(root) or not target.is_file()
                    or (fragment and fragment not in headings(target))):
                failures.append(f"{page.relative_to(root)} links to {target}#{fragment}")
    if failures:
        raise AssertionError("\n".join(failures))


class Documentation(unittest.TestCase):
    def test_fragments_need_a_real_heading(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / "docs").mkdir()
            (root / "docs/README.md").write_text("[Monitor](monitor.md#start)\n")
            page = root / "docs/monitor.md"
            page.write_text("# Start\n")
            check_links(root)
            page.write_text('<a name="start"></a>\n')
            with self.assertRaisesRegex(AssertionError, "monitor.md#start"):
                check_links(root)

    def test_example_headings_and_links_are_not_live(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / "docs").mkdir()
            page = root / "docs/README.md"
            sample = "~~~md\n# Ghost\n[bad](absent.md)\n~~~\n"
            page.write_text(sample)
            check_links(root)
            for link in ('[see](#ghost "example")', '[see][id]\n\n[id]: #ghost'):
                page.write_text(sample + link)
                with self.assertRaisesRegex(AssertionError, "#ghost"):
                    check_links(root)

    def test_new_guides_need_links_and_cannot_shadow_an_index(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            guide = root / "monitor/docs/extra/guide.md"
            guide.parent.mkdir(parents=True)
            (root / "docs").mkdir()
            (root / "docs/README.md").write_text("# Intro\n")
            guide.touch()
            with self.assertRaisesRegex(AssertionError, "extra/guide"):
                check_guides(root, ())
            guide.rename(guide.with_name("README.md"))
            with self.assertRaisesRegex(AssertionError, "extra/README"):
                check_links(root)

    def test_only_agent_discovery_can_live_outside_docs(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            instructions = root / "docs/agents/AGENTS.md"
            instructions.parent.mkdir(parents=True)
            instructions.write_text("# Instructions\n")
            entry = root / "AGENTS.md"
            entry.symlink_to("docs/agents/AGENTS.md")
            check_links(root)
            for path in ("README.md", "monitor/README.md", "hal/notes.md"):
                extra = root / path
                extra.parent.mkdir(exist_ok=True)
                extra.write_text("# Extra\n")
                with self.assertRaisesRegex(AssertionError, path):
                    check_links(root)
                extra.unlink()
            entry.unlink()
            entry.write_text(instructions.read_text())
            with self.assertRaisesRegex(AssertionError, "AGENTS.md"):
                check_links(root)

    def test_guides_reachable_from_introduction(self):
        self.assertTrue((ROOT / "AGENTS.md").is_symlink())
        self.assertEqual((ROOT / "AGENTS.md").resolve(), ROOT / "docs/agents/AGENTS.md")
        check_guides(ROOT)

    def test_an_unlinked_guide_is_not_a_reading_path(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / "docs").mkdir()
            intro = root / "docs/README.md"
            guide = root / "monitor/docs/README.md"
            guide.parent.mkdir(parents=True)
            guide.write_text("# Monitor\n")
            intro.write_text("`[Monitor](../monitor/docs/README.md)`\n")
            with self.assertRaisesRegex(AssertionError, "monitor/docs/README"):
                check_guides(root, ("monitor/docs/README.md",))
            intro.write_text("[Monitor](../monitor/docs/README.md)\n")
            check_guides(root, ("monitor/docs/README.md",))

    def test_component_ownership(self):
        check_ownership(ROOT)

    def test_reading_paths(self):
        check_links(ROOT)


class OwnershipExamples(unittest.TestCase):
    def test_component_needs_a_link_in_its_own_right(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            for path in ("sound/src/mixer.c", "docs/intro.md", ".build/tools/cc.py",
                         "notes/.local/scratch.S"):
                file = root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.touch()
            page = root / "docs/CONTEXT-MAP.md"
            page.parent.mkdir(exist_ok=True)
            link = "[Mixer](../sound/src/mixer.c)"
            page.write_text(f"## Where code belongs\n```text\n{link}\n```\n"
                            f"## Reading order\n{link}\n")
            with self.assertRaisesRegex(AssertionError, "sound.*Where code belongs"):
                check_ownership(root)
            for example in (f"`{link}`", f"<!--\n{link}\n-->", f"## Follow two commands on Q35\n{link}"):
                page.write_text(f"## Where code belongs\n{example}\n")
                with self.assertRaisesRegex(AssertionError, "sound.*Where code belongs"):
                    check_ownership(root)
            page.write_text(f"## Where code belongs\n{link}\n### Shared\n{link}\n")
            check_ownership(root)
            page.write_text(f"## Where code belongs\n{link}\n[Old route](../sound/missing.c)\n")
            check_ownership(root)
            with self.assertRaisesRegex(AssertionError, "sound/missing.c"):
                check_links(root)


if __name__ == "__main__":
    unittest.main()
