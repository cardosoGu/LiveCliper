from types import SimpleNamespace

from liveclips.control.discord_bot import ApproveModal


class FakeDesk:
    def __init__(self):
        self.calls = []

    async def handle(self, action, cid, note="", schedule=None):
        self.calls.append((action, cid, schedule))
        return "✅ Aprovado: entrou na fila."


def interaction():
    sent = []

    async def defer(**kw):
        pass

    async def followup(text, **kw):
        sent.append(text)

    return (SimpleNamespace(response=SimpleNamespace(defer=defer),
                            followup=SimpleNamespace(send=followup)), sent)


async def test_empty_time_approves_now():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    modal.when._value = ""
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [("approve", 7, None)] and sent == ["✅ Aprovado: entrou na fila."]


async def test_invalid_time_is_explained_and_nothing_is_approved():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    modal.when._value = "banana"
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [] and "Horário inválido" in sent[0]


async def test_valid_time_is_passed_as_utc_datetime():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    modal.when._value = "amanhã 18:00"
    inter, sent = interaction()
    await modal.on_submit(inter)
    [(action, cid, schedule)] = desk.calls
    assert schedule is not None and schedule.tzinfo is not None


async def test_unexpected_parse_error_gets_the_help_message(monkeypatch):
    import liveclips.control.discord_bot as bot

    def boom(text, now):
        raise OverflowError("date value out of range")

    monkeypatch.setattr(bot, "parse_schedule", boom)
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    modal.when._value = "31/12/9999 23:59"
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [] and "Horário inválido" in sent[0]
