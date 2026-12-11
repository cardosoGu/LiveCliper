from liveclips.control.discord_bot import to_discord_embed
from liveclips.control.embeds import EmbedData


def test_conversion_keeps_title_color_fields_footer_and_url():
    d = EmbedData(title="t" * 300, description="desc", color=0x2ECC71,
                  fields=(("A", "1", True), ("B", "", False)), footer="job #1", url="https://x")
    e = to_discord_embed(d)
    assert len(e.title) == 256 and e.description == "desc" and e.colour.value == 0x2ECC71
    assert [(f.name, f.value, f.inline) for f in e.fields] == [("A", "1", True), ("B", "—", False)]
    assert e.footer.text == "job #1" and e.url == "https://x"


def test_empty_description_and_url_are_omitted():
    e = to_discord_embed(EmbedData(title="t"))
    assert e.description is None and e.url is None and e.footer.text is None
