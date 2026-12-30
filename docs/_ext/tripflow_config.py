"""The `tripflow-config` directive: the config keys, from the specs."""

from docutils import nodes
from sphinx.util.docutils import SphinxDirective

from tripflow import config


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def _code(value: str) -> nodes.paragraph:
    return nodes.paragraph("", "", nodes.literal(value, value)) if value else nodes.paragraph()


def _table(fields: dict) -> nodes.table:
    table = nodes.table()
    group = nodes.tgroup(cols=4)
    table += group
    for width in (22, 22, 14, 42):
        group += nodes.colspec(colwidth=width)

    def row(cells):
        node = nodes.row()
        for cell in cells:
            node += nodes.entry("", cell)
        return node

    head = nodes.thead()
    head += row([nodes.paragraph(text=t) for t in ("Key", "Values", "Default", "Meaning")])
    body = nodes.tbody()
    for key, field in fields.items():
        values = " | ".join(field["args"]) if field["type"] == "option" else field["type"].replace("_", " ")
        meaning = field["help"] + (" (computer)" if field.get("user") else "")
        body += row([_code(key), nodes.paragraph(text=values), _code(_text(field["default"])),
                     nodes.paragraph(text=meaning.strip())])
    group += head
    group += body
    return table


class TripflowConfig(SphinxDirective):
    def run(self):
        self.env.note_dependency(str(config.TRIPS_SPEC_PATH))
        self.env.note_dependency(str(config.SETTINGS_SPEC_PATH))
        self.env.note_dependency(__file__)
        return self._sections(config.describe_configspec()["sections"], ())

    def _sections(self, sections: dict, path: tuple) -> list:
        built = []
        for name, spec in sections.items():
            here = (*path, name)
            # the built-in themes share the keys of any theme
            if path == ("themes",) and name != "__many__":
                continue
            depth = len(here)
            label = "[" * depth + ("NAME" if name == "__many__" else name) + "]" * depth
            section = nodes.section(ids=[nodes.make_id("-".join(here))])
            section += nodes.title(label, label)
            if spec.get("help"):
                section += nodes.paragraph(text=spec["help"])
            if spec["fields"]:
                section += _table(spec["fields"])
            section += self._sections(spec["sections"], here)
            built.append(section)
        return built


def setup(app):
    app.add_directive("tripflow-config", TripflowConfig)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
