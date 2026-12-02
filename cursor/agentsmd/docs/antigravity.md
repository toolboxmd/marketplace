# Antigravity CLI

AgentsMD installs three global [lifecycle hooks](https://antigravity.google/docs/hooks.md), one operations Skill and a link to the canonical rules. Standalone Antigravity and Chromeria chat can use the same installation. Use Python 3.11 or newer, Git and an Antigravity CLI with the 1.5.4 or newer hook protocol.

## Install and inspect

1. Run `agy --version`. Versions before 1.5.4 omit the required `cwd` and `hookEventName` hook fields. [CLI changelog](https://antigravity.google/docs/changelog.md)
2. Use the [shared setup](../README.md#install-boundary) for the stable release clone (`AGENTSMD_DIR`). Run these commands in the user's normal profile. Chromeria manages the private profiles it launches.

```sh
"$AGENTSMD_DIR/bin/agentsmd-global-instructions" install --host antigravity --source "$AGENTSMD_DIR/global/AGENTS.md"
"$AGENTSMD_DIR/bin/agentsmd-antigravity" install
"$AGENTSMD_DIR/bin/agentsmd-antigravity" inspect
"$AGENTSMD_DIR/bin/agentsmd-global-instructions" inspect --host antigravity --source "$AGENTSMD_DIR/global/AGENTS.md"
"$AGENTSMD_DIR/bin/project-direction" inspect --host antigravity
```

Look for `owned` in both the `hooks` and `skill` fields and a healthy native rules link. Loader inspection contains private preferences. Start a fresh session in your project. In `/hooks`, find the `agentsmd` group with `SessionStart`, `PreInvocation` and `PreToolUse` for `run_command`. In `/skills`, check that one `operations` resolves to the release's `skills/operations/SKILL.md`.

| Managed entry | Purpose |
| --- | --- |
| `~/.gemini/AGENTS.md` | Direct link to the stable release's global contract |
| `~/.gemini/config/hooks.json` | One named `agentsmd` group. Each command names the adapter in the stable release by absolute path so it works from any hook directory. |
| `~/.gemini/config/skills/operations` | Link to the stable release's operations Skill |

`GEMINI_HOME` selects a different profile. Chromeria chat requires global hook inheritance from #1092 and the inherited Skill directory. Its background helpers use separate profiles. Chat can run the adapter without an installed plugin or bundled MCP configuration. [Chromeria #1092](https://github.com/toolboxmd/chromeria/issues/1092)

Run the installer while other editors of the hooks file are idle. It preserves other hook groups. A modified `agentsmd` group, a conflicting Skill entry, malformed hook JSON or a symlink at the hooks file is reported for resolution. The CLI also scans workspace and ancestor `.agents/skills`, `~/.gemini/antigravity-cli/skills` and `~/.gemini/skills`. Inspect the source of any additional `operations` entry in `/skills` and resolve duplicates before relying on routing. [Customization discovery](https://antigravity.google/docs/customization-discovery.md)

## Update and uninstall

Keep the stable clone at the same path when updating to a new released tag. Repeat the install and inspection commands above. When moving the clone, uninstall using the previous release first. Uninstall removes the matching global hook group and direct Skill link. Other hook groups and edited entries are preserved. Repeating an uninstall with both entries absent succeeds.

```sh
"$AGENTSMD_DIR/bin/agentsmd-antigravity" uninstall
"$AGENTSMD_DIR/bin/agentsmd-global-instructions" uninstall --host antigravity --source "$AGENTSMD_DIR/global/AGENTS.md"
```

## Standalone plugin alternative

For standalone CLI use, the native plugin supplies the same hooks and the namespaced `agentsmd:operations` Skill. Choose either the global installation or this plugin in a profile. Both use the native rules link installed above.

Set `PLUGIN_SOURCE` to an extracted source archive of the same released tag. Installing from a live directory risks copying private preferences, Git metadata and untracked files. Check `agy plugin list --json` for a pre-existing plugin named `agentsmd` and confirm ownership before changing it.

```sh
agy plugin validate "$PLUGIN_SOURCE"
agy plugin install "$PLUGIN_SOURCE"
agy plugin list --json
```

Verify the enabled plugin's source and version. Antigravity loads its relative commands from the plugin root and discovers the Skill in its bundled `skills/` directory. To remove the owned plugin, run `agy plugin uninstall agentsmd`. The current CLI stages plugins in `~/.gemini/config/plugins/<name>/`. [CLI plugin guide](https://antigravity.google/docs/plugins.md) and [build guide](https://antigravity.google/docs/build-plugins.md)

## Hook behavior and verification limits

| Event | Result |
| --- | --- |
| `SessionStart` | Inject the complete Project Direction block or the full-read fallback, the conversation reminder and the operations pointer as persistent system messages. |
| `PreInvocation` | Compare the current context fingerprint with the last one delivered to this conversation. Inject changes and restore the latest block if the trajectory rewinds to or before its injection. Startup has no reported injection index. The first invocation bounds the two startup steps. A shorter history conservatively restores both. An unchanged invocation returns `{}`. |
| `PreToolUse` | Read `toolCall.args.CommandLine` on `run_command`. The shared Elon gate checks Issue, PR and REST creates through `gh`. Return `decision: "deny"` with the reason for a block, or `decision: "allow"` to continue normal permission checks. Both responses exit zero. |

Antigravity documents no hook injection size limit. AgentsMD uses its conservative 10,000 UTF-8 byte budget for the direction block, with hashes and full-read instructions when it exceeds that budget. That budget is unverified in a live CLI. The separate [rules limits](https://antigravity.google/docs/rules.md#size-limits-and-token-budgets) apply to the native global file. If the CLI shows a pointer or a truncated rule, the hook directs the agent to read the canonical file in full.

Antigravity documents no user-prompt, subagent-start or post-compaction hook. `PreInvocation` can run several times in one turn. After compaction or in a child that lacks the block, read the complete Project Direction files explicitly. Wrapper tests exercise the published commands without running Antigravity. Native discovery, history retention, subagent delivery and blocking in a signed-in session await Live Verification.
