"""Local fake upstream for browser/worker tests. Never enabled in Compose or production."""

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI, HTTPException, Request

app = FastAPI()
changed = (datetime.now(UTC) - timedelta(days=1)).replace(microsecond=0)
# TicketUpdate (close) results, kept in memory for the lifetime of the fixture process.
closed: set[int] = set()


@app.post("/Session")
def session():
    return {"SessionID": "fixture-session"}


@app.post("/Ticket/Search")
async def search(request: Request):
    body = await request.json()
    assert body["SessionID"] == "fixture-session"
    start = datetime.strptime(body["TicketLastChangeTimeNewerDate"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    end = datetime.strptime(body["TicketLastChangeTimeOlderDate"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return {"TicketID": list(range(1, 66))[: body["Limit"]] if start < changed < end else []}


@app.patch("/Ticket/{ticket_id}")
async def update(ticket_id: int, request: Request):
    body = await request.json()
    if body.get("SessionID") != "fixture-session" or not 1 <= ticket_id <= 65:
        return {"Error": {"ErrorCode": "TicketUpdate.AccessDenied", "ErrorMessage": "denied"}}
    if body["Ticket"]["State"] == "closed successful":
        closed.add(ticket_id)
    return {"TicketID": str(ticket_id), "TicketNumber": f"NU-{ticket_id}"}


@app.post("/test/reopen/{ticket_id}")
def reopen(ticket_id: int):
    """Test control: the requester reopens a ticket in Znuny."""
    closed.discard(ticket_id)
    return {"ok": True}


@app.get("/Ticket/{ticket_id}")
def ticket(ticket_id: int, request: Request):
    if ticket_id < 1 or ticket_id > 65 or request.query_params.get("SessionID") != "fixture-session":
        raise HTTPException(404)
    # The last ticket is closed history: imported, but never auto-routed.
    is_closed = ticket_id == 65 or ticket_id in closed
    return {
        "Ticket": [
            {
                "TicketID": ticket_id,
                "TicketNumber": f"NU-{ticket_id}",
                "Title": f"Тест импорта Znuny {ticket_id}",
                "Queue": "NU EngineeringDesk",
                "Service": "АСУ",
                "State": "closed successful" if is_closed else "open",
                "StateType": "closed" if is_closed else "open",
                "CustomerUserID": "fixture@example.invalid",
                "Created": changed.strftime("%Y-%m-%d %H:%M:%S"),
                "Changed": changed.strftime("%Y-%m-%d %H:%M:%S"),
                "Article": [
                    {
                        "SenderType": "customer",
                        "ContentType": "text/plain",
                        "Body": "Проверить контроллер. Данные из локального тестового источника.",
                    }
                ],
                "DynamicField": [{"Name": "Room", "Value": "Test Lab"}],
            }
        ]
    }
