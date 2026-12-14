# actions/overnight_queue.py

from workspace_store import store as workspace_store


def queue_overnight_task(
    parameters: dict,
    response: str | None = None,
    player=None,
    session_memory=None,
) -> str:
    """
    Queues one or more tasks for Ruvi to work on later, unattended, once the
    user has gone quiet for a while (see RuviLive._overnight_loop in main.py).

    parameters:
        - tasks (list[str]) preferred, or
        - task  (str) for a single task

    Returns a result string — Live API voices it automatically.
    """

    tasks = parameters.get("tasks")
    if not tasks:
        single = (parameters.get("task") or "").strip()
        tasks = [single] if single else []
    if isinstance(tasks, str):
        tasks = [tasks]

    tasks = [str(t).strip() for t in (tasks or []) if str(t).strip()]
    if not tasks:
        return "I didn't catch anything to queue for tonight."

    store = workspace_store()
    for task_text in tasks:
        store.add_overnight_task(task_text, source="voice")

    if player is not None:
        try:
            player.write_log(f"SYS: Queued {len(tasks)} task(s) for tonight.")
        except Exception:
            pass

    if len(tasks) == 1:
        return f'Got it — I\'ll work on "{tasks[0]}" once you\'ve gone quiet for a while tonight.'
    listed = "; ".join(tasks)
    return f"Got it — queued {len(tasks)} tasks for tonight: {listed}. I'll get to them once you've gone quiet."
