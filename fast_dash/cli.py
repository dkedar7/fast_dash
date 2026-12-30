# fast_dash/cli.py

import os
import sys
import argparse
from pathlib import Path

def create_project(project_name, port=8080, backend="flask"):
    """
    Create a new project folder with required files:
    - Dockerfile
    - requirements.txt
    - app.py with FastDash import

    ``backend="fastapi"`` scaffolds an ASGI app served by uvicorn, which
    streams ``stream=True`` and ``chat=`` updates in production; the default
    Flask app under plain gunicorn can't (#333).
    """
    fastapi = backend == "fastapi"
    # Create project directory
    project_dir = Path(os.getcwd()) / project_name
    
    # Check if directory already exists
    if project_dir.exists():
        print(f"Error: Project directory '{project_name}' already exists.")
        return 1
    
    # Create the directory
    project_dir.mkdir()
    print(f"Created project directory: {project_name}/")
    
    # Create Dockerfile
    serve = (
        f"uvicorn app:server --host 0.0.0.0 --port ${{PORT:-{port}}}" if fastapi
        else f"gunicorn app:server --bind :${{PORT:-{port}}}"
    )
    dockerfile_content = f"""FROM python:3.13-slim
ADD . /app
WORKDIR /app
RUN pip install --no-cache-dir -r requirements.txt
CMD {serve}
"""
    
    with open(project_dir / "Dockerfile", "w") as f:
        f.write(dockerfile_content)
    print(f"Created Dockerfile: {project_name}/Dockerfile")
    
    # Create empty requirements.txt
    with open(project_dir / "requirements.txt", "w") as f:
        if fastapi:
            f.write("fast-dash[fastapi]\n")      # brings fastapi and uvicorn
        else:
            f.write("fast-dash\n")
            f.write("gunicorn\n")
    print(f"Created requirements.txt: {project_name}/requirements.txt")
    
    # Create app.py with FastDash import
    with open(project_dir / "app.py", "w") as f:
        f.write("from fast_dash import FastDash\n\n")
        f.write("# Write the main callback function here\n")
        f.write("def simple_text_to_text(input_text: str) -> str:\n")
        f.write("    return input_text\n\n\n")
        f.write("# Initialize your FastDash application here\n")
        extra = ', backend="fastapi"' if fastapi else ""
        f.write(f"app = FastDash(simple_text_to_text, port={port}{extra})\n\n")
        f.write("server = app.server\n\n")
        f.write("if __name__ == '__main__':\n")
        f.write("    app.run()\n")
    print(f"Created app.py: {project_name}/app.py")
    
    print(f"\nProject '{project_name}' created successfully!")
    print(f"To get started, run:\n  cd {project_name}\n  pip install -r requirements.txt")
    
    return 0

def doctor():
    """Print the versions a Fast Dash web UI depends on, and any known clash.

    A blank page with no server error is usually a dash-mantine-components /
    React mismatch (#318); this names it.
    """
    from importlib.metadata import PackageNotFoundError, version

    from fast_dash.utils import _served_react_version, react_mismatch

    import fast_dash

    print(f"{'fast-dash':28} {fast_dash.__version__}")
    for pkg in ("dash", "dash-mantine-components", "dash-bootstrap-components"):
        try:
            v = version(pkg)
        except PackageNotFoundError:
            v = "not installed"
        print(f"{pkg:28} {v}")
    print(f"{'React (served by Dash)':28} {_served_react_version() or 'unknown'}")

    problem = react_mismatch()
    if problem:
        print(f"\nProblem: {problem}")
        return 1
    print("\nNo known version conflicts.")
    return 0


def doctor_stream(url, as_json=False, timeout=30.0):
    """Check that a running ``stream=True`` app really streams to a client (#352).

    Connects on the app's own transport (socket.io on Flask, the native
    WebSocket on ``backend="fastapi"``), presses Run once and exits 0 when
    updates arrive while the Run is still in flight; 1 otherwise.
    """
    import json

    from fast_dash.stream_check import check_stream, print_report

    ok, report = check_stream(url, timeout=timeout)
    if as_json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print_report(ok, report)
    return 0 if ok else 1


def _parse_invoke_inputs(pairs):
    """``["n=7", "label=hi"]`` as ``{"n": 7, "label": "hi"}``: JSON if it parses, else text."""
    import json

    inputs = {}
    for pair in pairs or []:
        name, sep, raw = pair.partition("=")
        if not sep or not name:
            raise ValueError(f"--invoke-input takes NAME=VALUE, got {pair!r}")
        try:
            inputs[name] = json.loads(raw)
        except ValueError:
            inputs[name] = raw
    return inputs


def doctor_mcp(url, as_json=False, timeout=30.0, invoke=False, invoke_inputs=None,
               config=None, write=False, config_path=None, force=False, wait=None,
               app=None, headers=None):
    """Smoke-test the MCP surface of the app running at ``url`` (#341).

    Exits 0 when an MCP client can initialize, list the Fast Dash tools and
    read a well-formed ``describe_app`` contract; 1 otherwise, so it works as
    a container HEALTHCHECK or a CI step. ``invoke=True`` also runs the app
    once through ``invoke`` and requires it to succeed (#357). ``config``
    (``claude``, ``cursor``, ``vscode`` or ``all``) prints the client config
    for ``url`` after a healthy check (#383); ``write=True`` merges it into
    the client's config file instead, and exits 1 if that was refused (#389).
    ``wait`` (seconds) polls until an app that is still starting comes up,
    so the check works as a startup gate (#392). ``app`` (an
    ``AppProcess``, from ``--app``) ends the wait early if the app exits and
    adds its details to the report (#395). ``headers`` go with every request,
    for an /mcp that needs credentials: the app's own ``mcp_auth`` (#427)
    or an authenticating proxy (#402).
    """
    import json
    import sys

    from fast_dash.mcp_check import check_mcp, print_report, wait_banner

    if wait and not as_json:
        print(wait_banner(url, wait))
        sys.stdout.flush()                      # visible in logs while polling
    ok, report = check_mcp(url, timeout=timeout, invoke=invoke,
                           invoke_inputs=invoke_inputs, config=config,
                           write=write, config_path=config_path, force=force,
                           wait=wait, give_up=app.died if app else None,
                           headers=headers)
    if app is not None:
        report["app"] = app.info()
    if as_json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print_report(ok, report, header=not wait)
    return 0 if ok and "write_error" not in report else 1


APP_WAIT = 60.0          # --app waits this long for the app to boot unless --wait says


def _parse_headers(raw_headers, bearer_env=None):
    """``{name: value}`` from ``--header "Name: value"`` and ``--bearer-env VAR``.

    Raises ``ValueError`` naming the bad flag, never echoing a value.
    """
    headers = {}
    for raw in raw_headers or []:
        name, sep, value = raw.partition(":")
        name, value = name.strip(), value.strip()
        # Never echo the raw value: it is usually a credential.
        if not sep:
            raise ValueError('--header takes "Name: value" (no ":" found)')
        if not name or any(c.isspace() for c in name):
            raise ValueError('--header needs a header name, without spaces, before ":"')
        headers[name] = value
    if bearer_env:
        token = os.environ.get(bearer_env, "")
        if not token.strip():
            raise ValueError(f"--bearer-env: ${bearer_env} is not set or empty")
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


def doctor_app(target, wait=None, as_json=False, **kwargs):
    """Boot ``target`` as a child process, run the ``--mcp`` check, stop it (#395).

    ``target`` is ``app.py``, ``app.py:app`` or ``mypkg.server:app``. The app
    serves on a free loopback port; the check waits for it (``wait``, default
    60s), fails at once with the app's exit code and output if it dies, and
    the app is stopped however the check ends.
    """
    from fast_dash.doctor_app import AppProcess

    proc = AppProcess(target)
    if not as_json:
        print(f"Starting {target} on port {proc.port} ...")
    try:
        with proc:
            return doctor_mcp(proc.url, as_json=as_json, wait=wait or APP_WAIT,
                              app=proc, **kwargs)
    except KeyboardInterrupt:
        print("Interrupted; the app was stopped.", file=sys.stderr)
        return 130


def main():
    """Main entry point for the CLI"""
    parser = argparse.ArgumentParser(
        description="FastDash CLI - Tools for creating and managing FastDash projects"
    )
    
    # Create subparsers for different commands
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    
    # Create command
    create_parser = subparsers.add_parser("create", help="Create a new FastDash project")
    create_parser.add_argument("project_name", help="Name of the project to create")
    create_parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port number for the FastDash app (default: 8080)"
    )
    create_parser.add_argument(
        "--backend",
        choices=["flask", "fastapi"],
        default="flask",
        help="Server backend: flask (gunicorn, the default) or fastapi "
             "(uvicorn; needed to stream stream=True / chat= apps in production)",
    )
    
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Check the installed versions for known conflicts, or with --mcp "
             "/ --stream a running app's MCP surface or streaming",
    )
    doctor_parser.add_argument(
        "--mcp",
        metavar="URL",
        help="Connect to a running app's MCP endpoint (e.g. "
             "http://127.0.0.1:8080/mcp) as an MCP client and check it. "
             "Needs the mcp package.",
    )
    doctor_parser.add_argument(
        "--stream",
        metavar="URL",
        help="Connect to a running stream=True app (e.g. http://127.0.0.1:8080/) "
             "the way the page does, press Run once, and check that updates "
             "arrive while it runs. Runs the app's function once.",
    )
    doctor_parser.add_argument(
        "--app",
        metavar="TARGET",
        help="Start the app yourself, check its MCP surface as --mcp does, "
             "then stop it. TARGET is app.py (a script that calls .run()), "
             "app.py:app or mypkg.server:app. Runs on a free local port.",
    )
    doctor_parser.add_argument(
        "--json", action="store_true",
        help="With --mcp, --app or --stream: print the full report as JSON",
    )
    doctor_parser.add_argument(
        "--header", action="append", metavar='"NAME: VALUE"', default=[],
        help="With --mcp or --app: send this header with every request, e.g. "
             "for a proxy or mcp_auth that guards /mcp (repeatable)",
    )
    doctor_parser.add_argument(
        "--bearer-env", metavar="VAR", default=None,
        help="With --mcp or --app: send Authorization: Bearer <$VAR>, so the "
             "token stays out of the command line and logs",
    )
    doctor_parser.add_argument(
        "--timeout", type=float, default=30.0,
        help="With --mcp or --stream: seconds to wait for the whole check (default: 30); "
             "with --wait, for each attempt",
    )
    doctor_parser.add_argument(
        "--wait", type=float, nargs="?", const=30.0, default=None, metavar="SECONDS",
        help="With --mcp: if the app isn't up yet, keep retrying for up to "
             "SECONDS (default: 30) instead of failing at once",
    )
    doctor_parser.add_argument(
        "--invoke", action="store_true",
        help="With --mcp: also run the app once through the invoke tool, with "
             "its current values, and fail if that fails. Runs the real callback.",
    )
    doctor_parser.add_argument(
        "--invoke-input", action="append", metavar="NAME=VALUE", default=[],
        help="With --mcp: an input value for the --invoke run (implies "
             "--invoke; repeatable; VALUE is JSON if it parses, else text)",
    )
    doctor_parser.add_argument(
        "--config", choices=("claude", "cursor", "vscode", "all"), default=None,
        help="With --mcp: after a healthy check, print the paste-ready MCP "
             "client config for the URL (all = every client)",
    )
    doctor_parser.add_argument(
        "--write", action="store_true",
        help="With --config CLIENT: merge the server into that client's config "
             "file (.mcp.json, .cursor/mcp.json or .vscode/mcp.json), keeping "
             "the servers already there",
    )
    doctor_parser.add_argument(
        "--config-path", metavar="PATH", default=None,
        help="With --write: the config file to merge into instead",
    )
    doctor_parser.add_argument(
        "--force", action="store_true",
        help="With --write: replace an existing server of the same name",
    )

    # Parse arguments
    args = parser.parse_args()

    if args.command == "doctor":
        if args.stream and (args.mcp or args.app):
            parser.error("--stream checks streaming on its own; don't combine it with --mcp or --app")
        if args.mcp and args.app:
            parser.error("--mcp checks a running app and --app starts one; use one")
        checks_mcp = bool(args.mcp or args.app)
        if (args.invoke or args.invoke_input) and not checks_mcp:
            parser.error("--invoke needs --mcp or --app")
        if args.config and not checks_mcp:
            parser.error("--config needs --mcp or --app")
        if args.wait is not None and not checks_mcp:
            parser.error("--wait needs --mcp or --app")
        if (args.header or args.bearer_env) and not checks_mcp:
            parser.error("--header and --bearer-env need --mcp or --app")
        if args.app and args.config:
            parser.error("--config needs --mcp: with --app the URL is a temporary "
                         "port that is gone once the check ends. Check with --app, "
                         "then register the app with --mcp at its real address.")
        if args.wait is not None and not args.wait > 0:
            parser.error("--wait takes a positive number of seconds")
        if args.write and not args.config:
            parser.error("--write needs --config CLIENT")
        if args.write and args.config == "all":
            parser.error("--write takes one client: --config claude, cursor or vscode")
        if (args.config_path or args.force) and not args.write:
            parser.error("--config-path and --force need --write")
        if checks_mcp:
            try:
                invoke_inputs = _parse_invoke_inputs(args.invoke_input)
                headers = _parse_headers(args.header, args.bearer_env)
            except ValueError as e:
                parser.error(str(e))
            options = dict(as_json=args.json, timeout=args.timeout, headers=headers or None,
                           invoke=args.invoke or bool(invoke_inputs),
                           invoke_inputs=invoke_inputs, config=args.config,
                           write=args.write, config_path=args.config_path,
                           force=args.force, wait=args.wait)
            if args.app:
                from fast_dash.doctor_app import parse_target
                try:
                    parse_target(args.app)
                except ValueError as e:
                    parser.error(str(e))
                return doctor_app(args.app, **options)
            return doctor_mcp(args.mcp, **options)
        if args.stream:
            return doctor_stream(args.stream, as_json=args.json, timeout=args.timeout)
        if args.json:
            parser.error("--json needs --mcp, --app or --stream")
        return doctor()

    while args.command == "create" and args.port is None:
        try:
            port_input = input("Enter a port number (8080 for Google Cloud Run and 7860 for HuggingFace Spaces). Leave blank to use 8080.\n")
        except EOFError:
            # No one to answer (a Docker RUN, CI, `< /dev/null`): take the
            # default the prompt promises for a blank answer (#347).
            print("No input; using port 8080.")
            args.port = 8080
            break
        if port_input.strip() == "":
            args.port = 8080
        else:
            try:
                port = int(port_input)
                if 1 <= port <= 65535:
                    args.port = port
                else:
                    print("Please enter a valid port number between 1 and 65535.")
            except ValueError:
                print("Please enter a valid integer port number.")

    # Handle commands
    if args.command == "create":
        return create_project(args.project_name, port=args.port, backend=args.backend)
    else:
        parser.print_help()
        return 1

if __name__ == "__main__":
    sys.exit(main())