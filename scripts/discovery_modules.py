"""Module discovery from the Gradle settings file, for static project discovery.

discover_settings(ctx, workspace) returns (settings, modules): the `settings`
part of a project profile (project name and module inventory) and the module
list, each module holding `path`, `directory`, `declaredIn` and `buildFile`.

The settings file is read as text. Only literal `include` arguments, a
literal `rootProject.name` and a literal `projectDir = file("...")` are used,
and only as top-level statements: an include or projectDir assignment inside a
block (a condition, a loop, a function, a callback) or guarded by an `if`,
`else`, `for` or `while` without braces may not run, so it is a finding and the
module inventory is unknown. Anything computed, included builds and
`includeFlat` also become findings on ctx. Module directories are resolved
from the Gradle root: the default directory of a module is below the directory
of its parent module, and an explicit `projectDir` is relative to the Gradle
root. A module whose directory, or whose parent's, cannot be known has no
directory. Module build files are looked for by name and never read.

Static only: this module starts no process, evaluates no text, reads no
environment variable and opens no network connection. Standard library only.
"""

import re

import discovery_core as core
import discovery_workspace

ROOT_PATH = ":"
MAX_VALUE = 200
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
KEYWORD = re.compile(r"(?<![\w$])(include|includeBuild|includeFlat)\b")
PROJECT_NAME = re.compile(r"^[ \t]*rootProject\s*\.\s*name\s*=(?!=)", re.M)
PROJECT_DIR = re.compile(r"(?<![\w$])projectDir\s*=(?!=)")
GUARDING_WORDS = ("if", "for", "while", "when")
PROJECT_CALL = re.compile(r"\s*project\s*\(\s*(.+?)\s*\)\s*\.\s*")
FILE_CALL = re.compile(r"\s*file\s*\(\s*(.+?)\s*\)\s*;?\s*")
OPENING, CLOSING = "([{", ")]}"


def _usable(value):
    """True for a value that may be copied into the profile."""
    return len(value) <= MAX_VALUE and not CONTROL.search(value)


def _module_path(literal):
    """The Gradle path of an include literal, or None when it is not usable."""
    path = literal if literal.startswith(":") else ":" + literal
    segments = path[1:].split(":")
    if not _usable(path) or any(s in ("", ".", "..") or "/" in s or "\\" in s
                                for s in segments):
        return None
    return path


def _relative_directory(literal):
    """A projectDir literal normalised below the Gradle root, or None."""
    if (not literal or not _usable(literal) or literal.startswith(("/", "~"))
            or "\\" in literal or re.match(r"^[A-Za-z]:", literal)):
        return None
    kept = []
    for segment in literal.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            if not kept:
                return None
            kept.pop()
        else:
            kept.append(segment)
    return "/".join(kept) or "."


def _line_end(text, offset):
    end = text.find("\n", offset)
    return len(text) if end < 0 else end


def _call_end(masked, opening):
    """Offset of the parenthesis that closes the one at opening, or the end."""
    depth = 0
    for index in range(opening, len(masked)):
        char = masked[index]
        if char in OPENING:
            depth += 1
        elif char in CLOSING:
            depth -= 1
            if depth == 0:
                return index
    return len(masked)


def _groovy_end(masked, start):
    """End of a call without parentheses: the end of the line unless the line
    ends with a comma, a ";" or a closing bracket of an enclosing block."""
    depth = 0
    index = start
    while index < len(masked):
        char = masked[index]
        if char in OPENING:
            depth += 1
        elif char in CLOSING:
            if depth == 0:
                return index
            depth -= 1
        elif depth == 0 and char == ";":
            return index
        elif depth == 0 and char == "\n":
            line_start = masked.rfind("\n", 0, index) + 1
            if not masked[line_start:index].rstrip().endswith(","):
                return index
        index += 1
    return len(masked)


def _guarded(masked, offset):
    """True when the statement at offset may not run: it follows `else`, `->`,
    `&&`, `||` or `?:`, or the closing parenthesis of `if (...)`, `for (...)`,
    `while (...)` or `when (...)`, with no brace between."""
    before = masked[:offset].rstrip()
    if before.endswith((")")):
        depth = 0
        for index in range(len(before) - 1, -1, -1):
            if before[index] == ")":
                depth += 1
            elif before[index] == "(":
                depth -= 1
                if depth == 0:
                    word = re.search(r"([A-Za-z_]\w*)\s*$", before[:index])
                    return bool(word) and word.group(1) in GUARDING_WORDS
        return False
    return bool(re.search(r"(?<![\w$])else$", before)) or before.endswith(
        ("->", "&&", "||", "?:"))


def _arguments(text, masked, start, end):
    """(start, end) of each argument between start and end, split at
    top-level commas; empty arguments are left out."""
    found, depth, begin = [], 0, start
    for index in range(start, end + 1):
        char = masked[index] if index < end else ","
        if char in OPENING:
            depth += 1
        elif char in CLOSING:
            depth -= 1
        elif char == "," and depth <= 0:
            if text[begin:index].strip():
                found.append((begin, index))
            begin = index + 1
    return found


def _include_arguments(text, masked, after):
    """(start, end) of the arguments of an include whose name ends at after,
    or None when the name is not used as a call. text holds the code with
    comments blanked; masked is text with string literals blanked too."""
    index = after
    while index < len(text) and text[index] in " \t":
        index += 1
    if index < len(text) and text[index] == "(":
        return _arguments(text, masked, index + 1, _call_end(masked, index))
    if index >= len(text) or text[index] in "\n=.,;)]}":
        return None
    return _arguments(text, masked, index, _groovy_end(masked, index))


class _Parser:
    """The declarations of one settings file."""

    def __init__(self, ctx, path, text):
        self.ctx = ctx
        self.path = path
        self.text = core.strip_comments(text)
        self.masked = core.mask_strings(self.text)
        self.declared = {}
        self.explicit = set()
        self.include_proof = []
        self.dynamic = False
        self.conditional = False
        self.directories = {}
        self.overrides = {}

    def line(self, offset):
        return core.line_of(self.text, offset)

    def unsupported(self, code, offset, message):
        self.ctx.add_finding(code, "unsupported", self.path, self.line(offset), message)

    def conditional_context(self, offset):
        """True when the statement at offset is not a top-level statement."""
        depth = self.masked.count("{", 0, offset) - self.masked.count("}", 0, offset)
        return depth != 0 or _guarded(self.masked, offset)

    def project_name(self):
        match = PROJECT_NAME.search(self.masked)
        if not match:
            return core.observation("not-detected", reason="not-declared")
        rest = self.text[match.end():_line_end(self.text, match.end())].strip()
        value = core.string_literal(rest.rstrip(";").strip())
        if value is None or not _usable(value):
            return core.observation("unknown", reason="not-literal")
        return core.observation("detected", value, evidence=[
            core.evidence(self.path, self.line(match.start()), "root-project-name")])

    def parse(self):
        plugin_blocks = core.find_blocks(self.text, "pluginManagement")
        for match in KEYWORD.finditer(self.masked):
            name, offset = match.group(1), match.start()
            if name == "includeBuild" and any(o < offset < c for o, c in plugin_blocks):
                self.ctx.add_finding("included-plugin-build", "info", self.path,
                                     self.line(offset),
                                     "A plugin build is included in pluginManagement; it "
                                     "is not inspected.")
            elif name in ("includeBuild", "includeFlat"):
                self.unsupported("composite-build", offset,
                                 "%s adds another build; included builds are not "
                                 "inspected." % name)
            else:
                conditional = self.conditional_context(offset)
                for start, end in _include_arguments(self.text, self.masked,
                                                     match.end()) or ():
                    self.include(start, end, conditional)
        for match in PROJECT_DIR.finditer(self.masked):
            self.project_dir(match)

    def include(self, start, end, conditional=False):
        argument = self.text[start:end]
        first = start + len(argument) - len(argument.lstrip())
        line = self.line(first)
        literal = core.string_literal(argument)
        path = _module_path(literal) if literal is not None else None
        if path is None:
            self.dynamic = True
            self.unsupported("dynamic-module-inclusion", first,
                             "An include argument is not a literal module path; the "
                             "module list may be incomplete.")
            return
        if conditional:
            self.conditional = True
            self.unsupported("conditional-module-inclusion", first,
                             "An include is inside a block or after a condition; it may "
                             "not run, so the module list may be incomplete.")
            return
        proof = core.evidence(self.path, line, "settings-include")
        self.include_proof.append(proof)
        self.explicit.add(path)
        segments = path[1:].split(":")
        for count in range(1, len(segments) + 1):
            self.declared.setdefault(":" + ":".join(segments[:count]), []).append(proof)

    def project_dir(self, match):
        line_start = self.text.rfind("\n", 0, match.start()) + 1
        target = PROJECT_CALL.fullmatch(self.text[line_start:match.start()])
        value = FILE_CALL.fullmatch(self.text[match.end():_line_end(self.text, match.end())])
        literal = core.string_literal(target.group(1)) if target else None
        module = _module_path(literal) if literal is not None else None
        directory = None
        if value:
            literal = core.string_literal(value.group(1))
            directory = _relative_directory(literal) if literal is not None else None
        if module is not None and self.conditional_context(match.start()):
            self.directories[module] = ""
            self.unsupported("conditional-project-directory", match.start(),
                             "A projectDir assignment is inside a block or after a "
                             "condition; the module directory is not known.")
            return
        if module is not None and directory is not None:
            self.directories[module] = directory
            self.overrides.setdefault(module, []).append(
                core.evidence(self.path, self.line(match.start()), "project-dir-override"))
            return
        if module is not None:
            self.directories[module] = ""
        self.unsupported("custom-project-directory", match.start(),
                         "A projectDir assignment is not file(\"<relative literal>\"); the "
                         "module directory is not known.")


def _module_directory(module, root, directories, memo=None):
    """The directory of a module relative to the inspected root, or "" when it
    cannot be known.

    An explicit projectDir is relative to the Gradle root. Otherwise the
    directory is the name of the module below the directory of its parent
    module, which is itself resolved the same way; a parent whose directory is
    unknown makes its children unknown.
    """
    memo = {} if memo is None else memo
    if module in memo:
        return memo[module]
    if module == ROOT_PATH:
        found = root
    elif module in directories:
        found = core.join(root, directories[module]) if directories[module] else ""
    else:
        parent, _, name = module.rpartition(":")
        parent_directory = _module_directory(parent or ROOT_PATH, root, directories, memo)
        found = core.join(parent_directory, name) if parent_directory else ""
    memo[module] = found
    return found


def _build_file(ctx, directory, explicit, missing_at):
    """The buildFile observation of a module directory; findings go to ctx."""
    if directory == "":
        return core.observation("unknown", reason="not-literal")
    kind = ctx.kind(directory)
    if kind == "link":
        ctx.note_link(directory)
        return core.observation("unknown", reason="symbolic-link")
    if kind == "unreadable":
        return core.observation("unknown", reason="unreadable")
    if kind != "dir":
        if explicit and missing_at:
            ctx.add_finding("module-directory-missing", "warning", missing_at[0],
                            missing_at[1], "The directory %s of an included module does "
                            "not exist." % directory)
        return core.observation("unknown", reason="module-directory-missing")
    found, blocked = discovery_workspace.regular_files(ctx, directory,
                                                       discovery_workspace.BUILD_FILES)
    proof = [core.evidence(p, 0, "build-file") for p in found]
    if len(found) > 1:
        ctx.add_finding("conflicting-build-files", "warning", directory, 0,
                        "Both build.gradle and build.gradle.kts exist in one module "
                        "directory.")
        return core.observation("unknown", reason="ambiguous", evidence=proof)
    if found:
        return core.observation("detected", found[0], evidence=proof)
    if blocked:
        return core.observation("unknown", reason=blocked)
    if explicit:
        ctx.add_finding("build-file-missing", "warning", directory, 0,
                        "An included module directory has no build file.")
    return core.observation("not-detected", reason="not-present")


def _module(ctx, path, directory, declared, explicit, missing_at):
    return {
        "path": path,
        "directory": directory,
        "declaredIn": core.evidence_list(declared),
        "buildFile": _build_file(ctx, directory, explicit, missing_at),
    }


def _implied_folder(module, named):
    """True for a parent of an included module, such as :core for
    include(":core:domain"), that is neither included nor given a projectDir
    and whose directory is known to hold no build file. It is only a folder,
    so it is not listed as a module. A parent with a build file, or whose
    build file cannot be known, is kept."""
    if named or module["path"] == ROOT_PATH:
        return False
    build = module["buildFile"]
    return build["status"] == "not-detected" or (
        build["status"] == "unknown" and build["reason"] == "module-directory-missing")


def _root_only(ctx, root, reason):
    unknown = core.observation("unknown", reason=reason)
    return ({"projectName": unknown, "moduleInventory": unknown},
            [_module(ctx, ROOT_PATH, root, [], False, None)])


def discover_settings(ctx, workspace):
    """(settings, modules) for the Gradle root found by discover_workspace."""
    if workspace["gradleRoot"]["status"] != "detected":
        unknown = core.observation("unknown", reason="no-gradle-root")
        return {"projectName": unknown, "moduleInventory": unknown}, []
    root = workspace["gradleRoot"]["value"]
    settings_file = workspace["settingsFile"]
    if settings_file["status"] != "detected":
        return _root_only(ctx, root, settings_file["reason"] or "file-missing")
    path = settings_file["value"]
    text, reason = ctx.read_text(path, core.MAX_SCRIPT_BYTES)
    if text is None:
        return _root_only(ctx, root, reason)
    parser = _Parser(ctx, path, text)
    project_name = parser.project_name()
    parser.parse()

    paths = sorted({ROOT_PATH} | set(parser.declared))
    limited = False
    modules = []
    memo = {}
    for module in paths:
        declared = parser.declared.get(module, [])
        directory = _module_directory(module, root, parser.directories, memo)
        missing_at = (path, min(e["line"] for e in declared)) if declared else None
        entry = _module(ctx, module, directory, declared + parser.overrides.get(
            module, []), module in parser.explicit, missing_at)
        if _implied_folder(entry, module in parser.explicit or module in parser.directories):
            continue
        if len(modules) == core.MAX_ITEMS:
            limited = True
            ctx.note_limit(path, "More than %d modules are declared; only the first %d by "
                           "path are listed." % (core.MAX_ITEMS, core.MAX_ITEMS))
            break
        modules.append(entry)

    if parser.dynamic:
        inventory = core.observation("unknown", reason="dynamic-include")
    elif parser.conditional:
        inventory = core.observation("unknown", reason="conditional-include")
    elif limited:
        inventory = core.observation("unknown", reason="limit-reached")
    else:
        inventory = core.observation("detected", evidence=parser.include_proof or [
            core.evidence(path, 0, "settings-file")])
    return {"projectName": project_name, "moduleInventory": inventory}, modules
