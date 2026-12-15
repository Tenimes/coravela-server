r"""Every overview analysis from one read of the demos:

    python -m src.app.compute data/*.dem --roster roster.txt --out workspace/teams/<id>/results
    python -m src.app.compute data/*.dem --team workspace/teams/<id>/team.json --out workspace/teams/<id>/results
    python -m src.app.compute --team workspace/teams/<id>/team.json        # its demos, into the results beside it

writes results/general/roles.json, results/general/pace.json and results/<map>/map_overview_<side>.json."""
from __future__ import annotations

from src.app.compute import map_overview, pace, roles
from src.app.compute.data import parser, team_from_args, write


def main(argv: list[str] | None = None) -> int:
    args = parser("python -m src.app.compute", __doc__).parse_args(argv)
    team = team_from_args(args)
    write(args.out / "general" / "roles.json", roles.result(team))
    write(args.out / "general" / "pace.json", pace.result(team))
    for mr in team.maps.values():
        for side in ("T", "CT"):
            res = map_overview.result(team, mr, side)
            write(args.out / res["map"] / f"map_overview_{side}.json", res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
