"""Stand-in for `gh` in the review tests: answers from the JSON fixture named by
FAKE_GH_FIXTURE and records every POST payload in it under `posted`. It refuses what a loose
fake would let pass and `gh` would not: another repository, a page left unread, a GraphQL
variable of the wrong type, a field or an item the query does not ask for.
"""

import base64
import json
import os
import re
import sys
from urllib.parse import unquote

FIELD = re.compile(r"(\w+)(?:\((?:(first|last): (\d+))?[^)]*\))?\s*(\{)?|\}")
NEXT_PAGE = re.compile(
    r"first: \d+, after: \$endCursor\) \{\s+pageInfo \{ hasNextPage endCursor \}")


def main(args):
    path = os.environ["FAKE_GH_FIXTURE"]
    with open(path, encoding="utf-8") as f:
        fixture = json.load(f)
    reply = answer(fixture, args)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(fixture, f)
    if reply is None:
        print(f"fake gh: unsupported call {args}", file=sys.stderr)
        return 2
    if isinstance(reply, str):
        print(reply, file=sys.stderr)
        return 1
    if isinstance(reply, int):
        print("HTTP 422: Unprocessable Entity", file=sys.stderr)
        return reply
    print(json.dumps(reply))
    return 0


def answer(fixture, args):
    repo, number = fixture.get("repo", "o/r"), fixture["pr"]["number"]
    if args[:2] == ["api", "user"]:
        return {"login": fixture.get("viewer", "me")}
    if args[:2] in (["pr", "view"], ["pr", "checks"]):
        if args[2:5] != [str(number), "-R", repo]:
            return "GraphQL: Could not resolve to a PullRequest"
        asked = args[args.index("--json") + 1].split(",")
        if args[1] == "view":
            return {field: fixture.get("view", {}).get(field) for field in asked}
        checks = fixture.get("checks") or "no checks reported on the 'feat/cache' branch"
        return checks if isinstance(checks, str) else [
            {field: check[field] for field in asked} for check in checks]
    if args[:2] == ["api", "graphql"]:
        given = variables(args)
        query = given.pop("query")
        if given != {**dict(zip(("owner", "name"), repo.split("/"))), "number": number}:
            return f"gh: a variable was provided invalid value: {given}"
        return paged(args, graphql(query, [{"pullRequest": {"reviewThreads": {"nodes": page}}}
                                           for page in fixture.get("threads", [[]])]))
    if args[:3] == ["api", "-X", "POST"]:
        with open(args[args.index("--input") + 1], encoding="utf-8") as f:
            fixture.setdefault("posted", []).append(json.load(f))
        return fixture.get("post_fails") or {"id": 99, "html_url": "https://g/review/99"}
    if args[0] != "api":
        return None
    endpoint = args[1]
    if "/contents/" in endpoint:
        path = unquote(endpoint.split("/contents/", 1)[1].split("?", 1)[0])
        text = fixture.get("contents", {}).get(path)
        return None if text is None else {
            "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
    lists = {f"repos/{repo}/pulls/{number}/files": "files",
             f"repos/{repo}/pulls/{number}/reviews": "reviews",
             f"repos/{repo}/issues/{number}/comments": "conversation"}
    if endpoint in lists:
        items = fixture.get(lists[endpoint], [])
        return paged(args, [items[i:i + 2] for i in range(0, len(items), 2)] or [[]])
    return fixture["pr"] if endpoint == f"repos/{repo}/pulls/{number}" else None


def variables(args):
    """GraphQL variables as `gh` types them: -F turns digits into an integer, -f never does."""
    pairs = [(flag, *pair.split("=", 1)) for flag, pair in zip(args, args[1:])
             if flag in ("-f", "-F")]
    return {key: int(value) if flag == "-F" and value.isdigit() else value
            for flag, key, value in pairs}


def paged(args, pages):
    return pages if {"--paginate", "--slurp"} <= set(args) else pages[0]


def graphql(query, pages):
    """One answer for each page `gh` reads: it stops at the first one unless the query takes the
    cursor and asks for the next."""
    asked = selection(iter(FIELD.findall(query)))
    return [{"data": select({"query": {"repository": page}}, asked)["query"]}
            for page in (pages if NEXT_PAGE.search(query) else pages[:1])]


def selection(tokens):
    """The fields a GraphQL query names, up to the brace that closes them: name, `first` or `last`
    with its number, and the fields inside."""
    asked = []
    for name, end, size, opens in tokens:
        if not name:
            break
        asked.append((name, end, int(size or 0), selection(tokens) if opens else None))
    return asked


def select(value, asked):
    """The part of `value` those fields ask for, which is all that GitHub answers."""
    if isinstance(value, list):
        return [select(item, asked) for item in value]
    if value is None or asked is None:
        return value
    answered = {}
    for name, end, size, inside in asked:
        answered[name] = select(value.get(name), inside)
        if end:
            nodes = answered[name]["nodes"]
            answered[name]["nodes"] = nodes[:size] if end == "first" else nodes[-size:]
    return answered


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
