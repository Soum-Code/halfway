# Halfway

**What happens to your data if an AI agent's tool dies halfway through, and the agent simply tries again?**

Halfway finds out. It runs an [MCP](https://modelcontextprotocol.io) server, kills it at each system call that
changes something, restarts it, repeats the same call, and compares the files on disk with a run that was never
interrupted. No language model is involved: the verdict comes from the data.

MCP lets a tool declare itself safe to repeat (`idempotentHint`), and a client may retry on the strength of that.
Halfway checks whether it is true.

## A real example

`filesystem-mcp` 2.0.0 (npm), tool `insert`, adding the line `x` to a file that contains `one`:

| | the file afterwards | what the agent is told |
|---|---|---|
| no crash | `one`, `x` | success |
| killed halfway, then retried | `x` | **success** |

The tool empties the file before writing the new text. The original text is gone, and nothing reports it.

## Try it

You need Docker. Everything runs in a container without network access.

```sh
docker build -t halfway .
sh run.sh python -m halfway examples/planted.json
```

```
SAFE         planted/atomic_order  (declared safe to repeat; 4/4 points; 2.0s)
TORN         planted/two_file_order  (declared safe to repeat; 7/7 points; 2.1s)
    killed before: openat stock.json.new   replay with: --tool two_file_order --point 3
    -work/stock.json: 9
```

To test your own server, install it in an image built `FROM halfway` (see `pilot/Dockerfile`) and describe it in a
file like `examples/planted.json`: the command that starts it, and for each tool some arguments and, if needed,
`setup` calls. `{work}` stands for the server's working folder. The exit code is 1 if a tool that is declared safe
to repeat turns out not to be, 2 if something could not be tested, and 0 otherwise, so it can run in CI.

## Verdicts

| verdict | after the crash and the retry |
|---|---|
| safe | same data as one clean run |
| litter | right data, plus leftover files |
| blocked | refused at first, right once a leftover lock is an hour old |
| duplicated | the work was done twice |
| torn | the data is wrong in some other way |
| stuck | the retry fails, or never answers |
| cannot tell | clean runs disagree, or some crash points could not be tested |

A tool passes only if **every** crash point was tested. Otherwise the answer is "cannot tell".

## Results on real servers

68 tools on 30 servers were crash-tested, at 929 crash points.

| | tools | servers |
|---|---|---|
| declared safe to repeat | 19 | 7 |
| of these, **broke that promise** | **5** | **3** |
| made no promise | 49 | 26 |
| of these, **lost data or got stuck** | **11** | **6** |

| server | tool | what goes wrong |
|---|---|---|
| `toon-memory` 4.5.0 | `memory_checkpoint` * | saves another checkpoint on every repeat, although it is documented to update one. Needs no crash |
| `hippo-memory` 3.31.0 | `hippo_learn` * | the markdown copy of the lesson is never written. The database is right, and the code treats the copy as best effort |
| `crbro-memory` 2.12.2 | `crbro_context` *, `crbro_map` *, `crbro_consolidate` *, `crbro_learn` | a leftover guard file blocks later calls until maintenance runs. The author chose this and says so in the code. `crbro_consolidate` also adds its summary twice |
| `filesystem-mcp` 2.0.0 | `insert`, `str_replace` | the user's text is lost |
| `project-knowledge-mcp` 1.0.6 | `register_project`, `register_feature`, `remove_feature` | earlier entries are lost |
| `tan-memory` 0.4.2 | `reminder_write` | earlier reminders are lost |
| `@j0hanz/filesystem-mcp` 2.23.0 | `move`, `create` | the moved file is left under a hidden name; the second of two files is never created |
| `memory-vault` 0.5.0 | `create`, `rename` | the index does not match the notes until the next successful change |

\* declared safe to repeat. These 16 tools come down to 10 separate causes.

Reported to the maintainers in December 2026:
[filesystem-mcp](https://github.com/domdomegg/filesystem-mcp/issues/54) (with a [fix](https://github.com/domdomegg/filesystem-mcp/pull/55)),
[project-knowledge-mcp](https://github.com/punic-pillars/project-knowledge-mcp/issues/15),
[tan-memory](https://github.com/heenljy/tan-memory/issues/1),
[toon-memory](https://github.com/LuiggiVal08/toon-memory/issues/4),
[crbro-memory](https://github.com/Octonove/crbro-memory/issues/7) and
[@j0hanz/filesystem-mcp](https://github.com/j0hanz/filesystem-mcp/issues/324).
Not reported: `hippo-memory`, where only a best-effort copy is affected, and `memory-vault`, which has no public issue tracker.

The official `@modelcontextprotocol/server-memory` 2.2.4 kept its promise: a crash can block it for a while, but the data
always ended up right.

**Simpler checks.** Only dropping the reply and retrying flags 6 of the 16. Calling the tool twice flags 14, but it
also flags 26 other tools, most of which just create a new record each time, and it cannot tell that from lost data.
Among the 5 broken promises it misses 2.

**False alarms.** Halfway flagged 43 tools. After checking by hand, 16 were real, 17 simply repeat their work and never
claimed otherwise, 7 were false alarms (only a log or a search index differed) and 3 are still unclear.

Every failure in this table was replayed five times with the same result each time, then checked by hand. For
most of them I also found the cause in the server's source. Details are in `pilot/checked.json`, raw results in `pilot/results.jsonl`.

### How the servers were chosen

Sixteen search terms, fixed in advance, matched 1,399 servers in the official MCP registry. Of these, 290 were npm
packages that run locally and need no settings. I chose 57 from their descriptions, at most two per publisher,
before testing any of them. 42 of the 57 started.

### What this does not show

- It is **not** an estimate for all MCP servers: the sample is small, npm only, and leans towards note and memory tools.
- I wrote one or two inputs per tool by hand. Other inputs may behave differently.
- The process is killed, not the machine. Losing power can do more damage, because unsaved disk buffers go too.
- Many of these windows last well under a millisecond. Halfway shows what can happen, not how often.
- Changes made through memory-mapped files or `io_uring` are not seen as crash points.
- Only local files are compared. Effects on remote services are not seen.
- Tools with more than 40 crash points were sampled, so they can fail here but never pass.
- Values that differ between clean runs, such as IDs and times, are ignored. A bug that only affects such a value is missed.

## How it works

1. Build a starting state, then run the call cleanly three times. Words that differ between those runs (IDs, hashes,
   process numbers) are ignored from then on.
2. Watch the call with `strace` to list every system call that changes a file, plus the reply itself. Each is a crash point.
3. For each point, start from a fresh copy, attach `strace` and have it send `SIGKILL` as that call begins. The run
   counts only if the log proves that this exact call was cut off.
4. Restart the server, repeat the call and compare. If the retry is refused, make the files an hour older and try
   once more, to tell a lock that expires from one that never does.

## Tests

```sh
sh test.sh
```

The suite runs Halfway on a server with 20 tools whose correct verdicts are known in advance, including two
bugs that Halfway itself once got wrong: a kill that missed its target, and a fault hidden in a second thread.

## Repeating the pilot

```sh
docker build -t halfway-pilot -f pilot/Dockerfile .
IMAGE=halfway-pilot sh run.sh python -m pilot.run pilot/commands.jsonl --max-points 40 --only filesystem-mcp/insert
python pilot/report.py pilot/results.jsonl
```

Leave out `--only` to run all of it, which takes about five minutes on a laptop when split three ways with `--shard`.
Package versions are pinned in `pilot/install.txt`, but not the versions of their own dependencies.

I repeated the whole pilot once on a freshly built image: 76 of 78 verdicts were the same, including all 16 failures in
the table. The other two moved between "cannot tell" and "safe" or "blocked".

## Related work

Crash-point testing is an old idea in file systems and databases. Halfway applies it to MCP tools and to the promise
they make about retries. As of December 2026, the closest work I found:

- [Checking Retry Transparency in Agent Tools](https://arxiv.org/abs/2611.23307) checks retry safety of agent tools
  against contracts written by hand. Halfway needs no contract: one clean run is the reference.
- [Promptly Crashed](https://arxiv.org/abs/2612.18011) also uses `strace` to explore crash points, including power loss,
  but tests what coding agents such as Claude Code do to files, not MCP servers or their retry hints.
- [oncecall](https://github.com/JASHD12/oncecall) audits MCP servers for repeated effects after a lost reply. It does not
  kill the server partway through a call. In this pilot, a lost reply alone revealed 6 of the 16 failures.

## Licence

MIT, see `LICENSE`.
