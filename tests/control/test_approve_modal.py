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


def pick(modal, day="now", hour="", minute=""):
    modal.day._values = [day]
    modal.hour._values = [hour] if hour else []
    modal.minute._values = [minute] if minute else []


def tomorrow(modal):
    return modal.day.options[2].value


async def test_now_approves_without_schedule():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    pick(modal)
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [("approve", 7, None)] and sent == ["✅ Aprovado: entrou na fila."]


async def test_time_without_day_is_explained_and_nothing_is_approved():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    pick(modal, hour="18")
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [] and "escolha o dia" in sent[0]


async def test_chosen_day_and_time_are_passed_as_utc_datetime():
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    pick(modal, tomorrow(modal), "18", "05")
    inter, sent = interaction()
    await modal.on_submit(inter)
    [(action, cid, schedule)] = desk.calls
    assert schedule.tzinfo is not None and schedule.minute == 5


async def test_unexpected_parse_error_gets_the_help_message(monkeypatch):
    import liveclips.control.discord_bot as bot

    def boom(*a, **k):
        raise OverflowError("date value out of range")

    monkeypatch.setattr(bot, "picked_schedule", boom)
    desk = FakeDesk()
    modal = ApproveModal(desk, 7)
    pick(modal)
    inter, sent = interaction()
    await modal.on_submit(inter)
    assert desk.calls == [] and "Horário inválido" in sent[0]
