"""Stand-in for `gh` in the pr_context tests: answers the reads pr_context.py makes from the
JSON fixture named by FAKE_GH_FIXTURE (`repo`, `pr`, `commits`, `checks`, and lists of pages:
`threads`, `reviews`, `rest`, and `conversation`). It refuses what a loose fake would let pass
and `gh` would not: another repository, a page left unread, a GraphQL variable of the wrong type,
a field or an item the query does not ask for.
"""

import json
import os
import re
import sys

FIELD = re.compile(r"(\w+)(?:\((?:(first|last): (\d+))?[^)]*\))?\s*(\{)?|\}")
NEXT_PAGE = re.compile(
    r"first: \d+, after: \$endCursor\) \{\s+pageInfo \{ hasNextPage endCursor \}")


def main(args):
    with open(os.environ["FAKE_GH_FIXTURE"], encoding="utf-8") as f:
        reply = answer(json.load(f), args)
    if isinstance(reply, str):
        print(reply, file=sys.stderr)
        return 1
    print(json.dumps(reply))
    return 0


def answer(fixture, args):
    """What `gh` prints as JSON, or its error message."""
    pr, repo = fixture["pr"], fixture.get("repo", "o/r")
    if args[:2] == ["repo", "view"]:
        return {"nameWithOwner": repo}
    if args[:2] == ["api", "user"]:
        return {"login": fixture.get("viewer", "me")}
    if args[:2] in (["pr", "view"], ["pr", "checks"]):
        if args[2:5] != [str(pr["number"]), "-R", repo]:
            return "GraphQL: Could not resolve to a PullRequest"
        asked = args[args.index("--json") + 1].split(",")
        if args[1] == "view":
            return {field: pr[field] for field in asked}
        if not fixture.get("checks"):
            return fixture.get("checks_error", "no checks reported on the 'fix/7' branch"
                               if fixture["commits"] else "no commit found on the pull request")
        return [{field: check[field] for field in asked} for check in fixture["checks"]]
    if args[:2] == ["api", "graphql"]:
        given = variables(args)
        query, owner_name = given.pop("query"), dict(zip(("owner", "name"), repo.split("/")))
        if given != {**owner_name, "number": pr["number"]}:
            return f"gh: a variable was provided invalid value: {given}"
        listed = "reviews" if "reviews(" in query else "threads"
        return paged(args, graphql(query, [repository(fixture, items)
                                           for items in fixture.get(listed, [[]])]))
    pages = {f"repos/{repo}/pulls/{pr['number']}/comments": "rest",
             f"repos/{repo}/issues/{pr['number']}/comments": "conversation"}
    if args[0] == "api" and args[1] in pages:
        return paged(args, fixture.get(pages[args[1]], [[]]))
    return f"fake gh: unsupported call {args}"


def variables(args):
    """GraphQL variables as `gh` types them: -F turns digits into an integer, -f never does."""
    pairs = [(flag, *pair.split("=", 1)) for flag, pair in zip(args, args[1:])
             if flag in ("-f", "-F")]
    return {key: int(value) if flag == "-F" and value.isdigit() else value
            for flag, key, value in pairs}


def paged(args, pages):
    return pages if {"--paginate", "--slurp"} <= set(args) else pages[0]


def repository(fixture, items):
    """All that the fixture knows of the repository, with one page of threads or reviews."""
    pr = fixture["pr"]
    return {"viewerPermission": fixture.get("permission", "WRITE"), "pullRequest": {
        "authorAssociation": fixture.get("association", "MEMBER"), "author": pr["author"],
        "headRepository": pr["headRepository"] and {
            "viewerPermission": fixture.get("head_permission", "WRITE")},
        "commits": {"nodes": [{"commit": {"committedDate": date}} for date in fixture["commits"]]},
        "reviewThreads": {"nodes": items}, "reviews": {"nodes": items}}}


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
