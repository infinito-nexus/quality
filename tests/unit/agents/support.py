from quality.bots.agents.online import agent_hits
from quality.bots.agents.switch import Agents
from quality.bots.online import remote_of
from quality.ruledata import load
from tests.unit.bots.support import REPO, RULES, SLUG, fake_github, variant

FORBIDDEN = {"status": 403, "body": {"message": "Resource not accessible by integration"}}
ACCOUNTS = ("/users/", "/apps/")


def answer(body) -> dict:
    return {"status": 200, "body": body}


def excepting(*secrets: str) -> Agents:
    return Agents(dict.fromkeys(secrets, "read-only login"), {}, {}, {})


def asked(changes: dict, rule: str, agents: Agents) -> tuple:
    """
    Args:
        changes: Request key below the repository, or of an account, to its
            answer.
        rule: Id of the only rule that runs.
        agents: What .quality/agents.yml declares.

    Returns:
        ((path, reason) per finding, the notes without their prefix, the
        paths asked for below the repository).
    """
    paths = {path if path.startswith(ACCOUNTS) else f"{REPO}{path}": body for path, body in changes.items()}
    github, transport = fake_github(variant({f"GET {path}": body for path, body in paths.items()}))
    remote = remote_of(github, SLUG)
    before = len(transport.calls)
    hits, notes = agent_hits(load(RULES).select([rule]), github, remote, agents)
    found = [(hit.path.removeprefix(f"github.com/{SLUG}/"), hit.value) for hit in hits]
    told = [note.removeprefix(f"not_covered: {rule}: ").replace(REPO, "") for note in notes]
    return found, told, [path.removeprefix(REPO) for _method, path, _body in transport.calls[before:]]
