"""Tests for the presentation-neutral document and navigation layer."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from winhlp.lib.cnt import load_cnt
from winhlp.lib.document import HelpDocument, HelpNavigator
from winhlp.lib.hlp import HelpFile
from winhlp.lib.internal_files.topic import ParsedTopic, TextSpan, TopicTextBlock
from winhlp.lib.layout import layout_topic

DATA = os.path.join(os.path.dirname(__file__), "data")


def test_smarttop_context_hash_link_resolves_to_intended_topic():
    hlp = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP"))
    document = hlp.get_document()

    target = document.resolve_target("topic:00000427")

    assert target.kind == "topic"
    assert target.topic is not None
    assert target.topic.title == "How to use SmartTop"
    assert hlp.get_document() is document


def test_unknown_context_hash_links_remain_unresolved():
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()

    for kind in ("topic", "popup"):
        target = document.resolve_target(f"{kind}:7FFFFFFF")
        assert target.kind == "unresolved"
        assert target.topic is None
        assert not target.navigable


def test_win30_tomap_resolves_topic_links_and_browse_numbers():
    helpfile = HelpFile(filepath=os.path.join(DATA, "FXSEARCH.HLP"))
    document = helpfile.get_document()

    assert helpfile.tomap.get_index_topic_position() == 12
    assert helpfile.tomap.get_topic_position(17) == 2178
    assert document.topic_by_number(17) is document.topics[1]
    assert document.resolve_target("topic:TOPIC17").topic is document.topics[1]
    assert document.browse_next(document.topics[1]) is document.topics[2]


def test_full_text_search_is_case_insensitive_and_uses_all_terms():
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()

    results = document.search("VERY easy USE")

    assert [topic.title for topic in results] == ["How to use SmartTop"]
    assert document.search("") == list(document.topics)


def test_navigation_history_and_popup_resolution():
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    navigator = HelpNavigator(document)
    first = navigator.current
    second = document.resolve_target("topic:00000427").topic

    navigator.go_to(second)
    assert navigator.current is second
    assert navigator.back() is first
    assert navigator.forward() is second

    popup = document.resolve_target("popup:193ADDD8")
    assert popup.kind == "popup"
    assert popup.topic is not None
    assert "Shareware is copyrighted software" in popup.topic.get_plain_text()


def test_topic_content_blocks_preserve_table_position_and_legacy_lists():
    hlp = HelpFile(filepath=os.path.join(DATA, "win95", "MSNINT.HLP"))
    topic = next(topic for topic in hlp.get_topics() if topic.tables)
    kinds = [block.kind for block in topic.content_blocks]

    assert "table" in kinds
    assert kinds.index("table") < max(i for i, kind in enumerate(kinds) if kind == "text")
    assert sum(kind == "table" for kind in kinds) == len(topic.tables)
    assert [
        span for block in topic.content_blocks if block.kind == "text" for span in block.text_spans
    ] == topic.text_spans


def test_system_contents_offset_selects_initial_topic():
    helpfile = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP"))
    intended = helpfile.get_topics()[2]
    helpfile.system.records = [
        record
        for record in helpfile.system.records
        if not (isinstance(record, dict) and record.get("type") == "CONTENTS")
    ]
    helpfile.system.records.append({"type": "CONTENTS", "contents_offset": intended.topic_offset})

    assert HelpDocument(helpfile).initial_topic is intended


def test_cnt_parser_preserves_books_levels_targets_and_diagnostics(tmp_path: Path):
    (tmp_path / "included.cnt").write_text(
        ":Base OTHER.HLP\n1 Included=CTX_INCLUDED\n:Index Other index=OTHER.HLP\n",
        encoding="cp1252",
    )
    path = tmp_path / "sample.cnt"
    path.write_text(
        ":Title Example Help\n:Base SAMPLE.HLP\n1 Introduction=CTX_INTRO\n"
        "1 Tasks\n2 First task=CTX_TASK\n:Include included.cnt\n:Include ../unsafe.cnt\n",
        encoding="cp1252",
    )

    contents = load_cnt(path)

    assert contents.title == "Example Help"
    assert contents.base_file == "SAMPLE.HLP"
    assert [(entry.label, entry.level, entry.kind) for entry in contents.entries] == [
        ("Introduction", 0, "topic"),
        ("Tasks", 0, "book"),
        ("First task", 1, "topic"),
        ("Included", 0, "topic"),
    ]
    assert contents.entries[-1].base_file == "OTHER.HLP"
    assert [(index.label, index.target, index.base_file) for index in contents.indices] == [
        ("Other index", "OTHER.HLP", "OTHER.HLP")
    ]
    assert "not a sibling" in contents.diagnostics[0]


def test_cnt_sibling_lookup_ignores_filename_case(tmp_path: Path):
    help_path = tmp_path / "manual.hlp"
    help_path.write_bytes(b"")
    (tmp_path / "manual.cnt").write_text(":Title Manual\n1 Chapter=TOPIC\n", encoding="cp1252")
    helpfile = SimpleNamespace(
        filepath=str(help_path),
        system=SimpleNamespace(cnt_filename="MANUAL.CNT", encoding="cp1252"),
        get_topics=lambda: [],
    )

    document = HelpDocument(helpfile)

    assert document.cnt is not None
    assert document.cnt.title == "Manual"


def test_cnt_include_cycles_and_missing_files_are_diagnostics(tmp_path: Path):
    (tmp_path / "one.cnt").write_text(":Include two.cnt\n:Include missing.cnt\n", encoding="cp1252")
    (tmp_path / "two.cnt").write_text(":Include one.cnt\n", encoding="cp1252")

    contents = load_cnt(tmp_path / "one.cnt")

    assert any("include cycle" in diagnostic for diagnostic in contents.diagnostics)
    assert any("missing.cnt" in diagnostic for diagnostic in contents.diagnostics)


def test_cnt_include_finds_sibling_with_different_case(tmp_path: Path):
    (tmp_path / "CHILD.CNT").write_text("1 Child=CTX_CHILD\n", encoding="cp1252")
    root = tmp_path / "root.cnt"
    root.write_text(":Include child.cnt\n", encoding="cp1252")

    document = load_cnt(root)

    assert [entry.label for entry in document.entries] == ["Child"]
    assert not document.diagnostics


def test_cnt_accepts_tabs_between_fields(tmp_path: Path):
    path = tmp_path / "manual.cnt"
    path.write_text(":Title\tManual\n1\tChapter=CTX_CHAPTER\n", encoding="cp1252")

    document = load_cnt(path)

    assert document.title == "Manual"
    assert [(entry.label, entry.reference) for entry in document.entries] == [("Chapter", "CTX_CHAPTER")]
    assert not document.diagnostics


def test_included_contents_references_use_their_own_base_file(tmp_path: Path):
    (tmp_path / "child.cnt").write_text(":Base CHILD.HLP\n1 Child=CTX_CHILD\n", encoding="cp1252")
    (tmp_path / "root.cnt").write_text(":Base ROOT.HLP\n:Include child.cnt\n", encoding="cp1252")
    topic = ParsedTopic(
        topic_number=1, title="Local collision", context_names=["CTX_CHILD"], topic_offset=100, raw_data={}
    )
    fake = SimpleNamespace(filepath=str(tmp_path / "ROOT.HLP"), system=None, get_topics=lambda: [topic])
    document = HelpDocument(fake)
    document.cnt = load_cnt(tmp_path / "root.cnt")

    entry = document.contents_entries()[0]

    assert entry.topic is None
    assert entry.target == "CTX_CHILD@CHILD.HLP"
    assert document.resolve_cnt_target(entry.target).kind == "external"


def test_real_index_preserves_keyword_type_hierarchy_and_multiple_targets():
    document = HelpFile(filepath=os.path.join(DATA, "win95", "WINDOWS.HLP")).get_document()
    entries = document.index_entries()

    assert entries
    assert all(entry.keyword_type for entry in entries)
    assert any(entry.level == 1 for entry in entries)
    assert any(len(entry.topics) > 1 for entry in entries)
    assert all(entry.label for entry in entries)


def test_allowlisted_navigation_macros_resolve_but_arbitrary_macros_do_not():
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    context = document.topics[1].context_names[0]

    safe = document.resolve_target(f'macro:JumpID("", "{context}")')
    unsafe = document.resolve_target('macro:ExecFile("calc.exe")')

    assert safe.kind == "topic"
    assert safe.topic is document.topics[1]
    assert unsafe.kind == "macro"
    assert "not supported" in unsafe.detail


@pytest.mark.parametrize("name", ["JumpID", "JI"])
def test_jump_id_full_name_and_alias_resolve(name):
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    topic = document.topics[1]
    assert document.resolve_target(f'macro:{name}("{topic.context_names[0]}")').topic is topic


def test_navigation_macro_preserves_windows_path_separators():
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()

    target = document.resolve_target(r'macro:JI("C:\HELP\OTHER.HLP", "CTX")')

    assert target.kind == "external"
    assert "file:C:\\HELP\\OTHER.HLP" in target.original


@pytest.mark.parametrize(
    "name, kind, field",
    [
        ("JumpContext", "external", "context_id:0x427"),
        ("JC", "external", "context_id:0x427"),
        ("PopupContext", "external", "context_id:0x427"),
        ("PC", "external", "context_id:0x427"),
        ("JumpHash", "external", "context_hash:1063"),
        ("JH", "external", "context_hash:1063"),
        ("PopupHash", "external", "context_hash:1063"),
    ],
)
def test_numeric_navigation_macros_preserve_external_destination(name, kind, field):
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    target = document.resolve_target(f"macro:{name}(`other.hlp', 0x427)")
    assert target.kind == kind
    assert field in target.original
    assert "file:other.hlp" in target.original
    assert target.open_as_popup == name.casefold().startswith(("popup", "pc"))


@pytest.mark.parametrize("name", ["JumpHash", "JH"])
def test_local_jump_hash_resolves_topic(name):
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    target = document.resolve_target(f"macro:{name}(0x427)")
    assert target.kind == "topic"
    assert target.topic.title == "How to use SmartTop"


@pytest.mark.parametrize("name", ["PopupHash"])
def test_local_popup_hash_resolves_popup(name):
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    target = document.resolve_target(f"macro:{name}(193ADDD8)")
    assert target.kind == "popup"
    assert target.topic is not None


@pytest.mark.parametrize("name", ["ALink", "AL", "KLink", "KL"])
def test_keyword_navigation_aliases_accept_backtick_strings(name):
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    entry = next(entry for entry in document.index_entries() if entry.topics)
    target = document.resolve_target(f"macro:{name}(`{entry.target}')")
    assert target.navigable


@pytest.mark.parametrize("macro", ["JI(`unterminated)", "JI(Nested(Call))", "JH(not-a-number)"])
def test_malformed_navigation_macros_fail_safely(macro):
    document = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP")).get_document()
    target = document.resolve_target(f"macro:{macro}")
    assert not target.navigable


def test_navigation_macro_backtick_quotes_preserve_arguments():
    from winhlp.lib.macros import parse_navigation_macro

    macro = parse_navigation_macro(r"JI(`C:\HELP\OTHER.HLP', `User\'s topic, (details)')")
    assert macro.arguments == (r"C:\HELP\OTHER.HLP", "User's topic, (details)")
    assert parse_navigation_macro("JI(`', `CTX')").arguments == ("", "CTX")
    assert parse_navigation_macro("AL(`one;two', 0, `', `')").arguments == ("one;two", "0", "", "")
    assert parse_navigation_macro("JI(`unterminated)") is None


def test_layout_uses_record_offsets_for_fixed_boundary():
    fixed = TopicTextBlock(text_spans=[TextSpan(text="fixed", raw_data={})], source_offset=100, source_end_offset=110)
    scrolling = TopicTextBlock(
        text_spans=[TextSpan(text="scrolling", raw_data={})], source_offset=110, source_end_offset=120
    )
    topic = ParsedTopic(
        topic_offset=100,
        non_scroll_offset=110,
        content_blocks=[fixed, scrolling],
        text_spans=[*fixed.text_spans, *scrolling.text_spans],
        raw_data={},
    )

    layout = layout_topic(topic)

    assert layout.fixed_blocks == (fixed,)
    assert layout.scrolling_blocks == (scrolling,)


def test_gid_contents_use_flags_levels_and_keyed_jumps():
    topic = ParsedTopic(topic_number=1, title="Child", context_names=["CTX_CHILD"], topic_offset=100, raw_data={})
    fake = SimpleNamespace(
        filepath="sample.gid",
        system=None,
        get_topics=lambda: [topic],
        cnttext=SimpleNamespace(titles={1: "Book", 2: "Child"}, title="", base_file=""),
        cntjump=SimpleNamespace(jumps={2: "CTX_CHILD"}),
        flags=SimpleNamespace(contents_flags=[0x10, 0x22]),
        keyword_search_files={},
        keyword_index_files={},
    )

    entries = HelpDocument(fake).contents_entries()

    assert [(entry.label, entry.level, entry.kind) for entry in entries] == [
        ("Book", 0, "book"),
        ("Child", 1, "topic"),
    ]
    assert entries[1].topic is topic


def test_real_gid_contents_are_parsed_by_key():
    gid = HelpFile(filepath=os.path.join(DATA, "gid", "odbcinst.GID"))

    assert gid.cnttext.title == "ODBC Help"
    assert gid.cnttext.base_file == "odbcinst.hlp"
    assert gid.cnttext.titles[1] == "User DSN Tab"
    assert gid.cntjump.jumps[1] == "User_DSN_Tab>ref"
    assert gid.flags.contents_flags == [0x12] * 5

    contents = HelpDocument(gid).cnt
    assert [(entry.label, entry.level, entry.reference) for entry in contents.entries[:2]] == [
        ("User DSN Tab", 0, "User_DSN_Tab>ref"),
        ("System DSN Tab", 0, "System_DSN_Tab>ref"),
    ]


def test_cnt_base_naming_this_file_resolves_locally(tmp_path):
    source = Path(DATA) / "SMARTTOP.HLP"
    target = tmp_path / "SMARTTOP.HLP"
    target.write_bytes(source.read_bytes())
    document = HelpDocument(HelpFile(filepath=str(target)))
    context = document.topics[1].context_names[0]
    document.cnt = SimpleNamespace(base_file="smarttop.hlp", entries=(), indices=())

    resolved = document.resolve_cnt_target(context)

    assert resolved.kind == "topic"
    assert resolved.topic is document.topics[1]


def test_external_context_hash_fields_resolve_signed_and_unknown_values():
    topic = ParsedTopic(topic_number=1, topic_offset=100, raw_data={})
    document = HelpDocument(
        SimpleNamespace(
            filepath="sample.hlp",
            system=None,
            get_topics=lambda: [topic],
            context=SimpleNamespace(context_map={-1: 100}),
        )
    )

    assert document.topic_for_link_fields({"context_hash": "-1"}) is topic
    assert document.topic_for_link_fields({"context_hash": "0xFFFFFFFF"}) is topic
    assert document.topic_for_link_fields({"context_hash": "42"}) is None


@pytest.mark.parametrize("filename", ["MSNINT.HLP", "WINDOWS.HLP"])
def test_associative_keywords_load_without_optional_map(filename):
    helpfile = HelpFile(filepath=os.path.join(DATA, "win95", filename))
    assert "|AWMAP" not in helpfile.directory.files
    keywords = helpfile.get_all_keywords("A")
    assert keywords
    assert helpfile.search_keywords("A", keywords[0])
    stats = helpfile.get_keyword_search_statistics()["character_stats"]["A"]
    assert stats["keywords"] == len(keywords)
    assert stats["map_entries"] == 0
    target = helpfile.get_document().resolve_target(f'macro:AL("{keywords[0]}")')
    assert target.navigable


def test_empty_cnt_directives_do_not_prevent_document_or_html_loading(tmp_path):
    from winhlp.lib.html import export_html

    helpfile = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP"))
    helpfile.filepath = str(tmp_path / "manual.hlp")
    helpfile.system.cnt_filename = "manual.cnt"
    (tmp_path / "manual.cnt").write_text(":\n:  \t\n1 Introduction=HO\n")
    document = helpfile.get_document()
    assert len(document.cnt.diagnostics) == 2
    assert document.contents_entries()[0].topic is document.topic_by_context_name("HO")
    assert "How to use SmartTop" in export_html(helpfile)


@pytest.mark.parametrize("filename", ["FXSEARCH.HLP", "SMARTTOP.HLP", "win95/MSNINT.HLP"])
def test_parsed_hotspots_resolve_like_span_targets(filename):
    document = HelpFile(filepath=os.path.join(DATA, filename)).get_document()
    checked = 0
    for topic in document.topics:
        for mapping in topic.hotspot_mappings:
            if mapping.target.startswith(("topic:", "popup:", "macro:")):
                expected = document.resolve_target(mapping.target)
                resolved = document.resolve_hotspot(mapping)
                assert resolved == expected
                if expected.navigable:
                    checked += 1
                # Older callers may still supply a bare reference.
                bare = mapping.model_copy(update={"target": mapping.target.partition(":")[2]})
                assert document.resolve_hotspot(bare) == expected
    assert checked


@pytest.mark.parametrize("include_map", [False, True])
def test_keyword_index_set_supports_optional_map(include_map):
    helpfile = HelpFile(filepath=os.path.join(DATA, "SMARTTOP.HLP"))
    # Reuse real keyword records under the MediaView K-0 index names. The two
    # families share the B-tree/data layout but use separate loading paths.
    for suffix in ("WBTREE", "WDATA"):
        helpfile.directory.files[f"|0K{suffix}"] = helpfile.directory.files[f"|K{suffix}"]
    if include_map:
        helpfile.directory.files["|0KWMAP"] = helpfile.directory.files["|KWMAP"]
    helpfile.system.keyword_indices = ["0"]
    helpfile.keyword_index_files = helpfile._parse_keyword_index_files()
    keywords = helpfile.get_all_keyword_indices("0")
    assert keywords == helpfile.get_all_keywords("K")
    assert helpfile.search_keyword_indices("0", keywords[0]) == helpfile.search_keywords("K", keywords[0])
    stats = helpfile.get_keyword_index_statistics()["character_stats"]["0"]
    assert bool(stats["map_entries"]) == include_map
    entries = helpfile.get_document().index_entries()
    assert any(entry.source == "index" and entry.keyword_type == "0" and entry.topics for entry in entries)
