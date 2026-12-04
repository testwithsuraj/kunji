---
title: "Shell completion"
description: "Turn on tab completion for kunji in bash, zsh, fish and PowerShell. How to install it, reload your shell, and remove it again."
sidebar:
  order: 14
---

Tab completion fills in kunji commands and options for you. Type `kunji his` and press
<kbd>Tab</kbd>, and your shell completes it to `kunji history`.

kunji uses [Typer](https://typer.tiangolo.com/)'s completion support. It works for bash, zsh,
fish and PowerShell. Check that `kunji` runs from your terminal first, because the completion
calls `kunji` each time you press <kbd>Tab</kbd>.

```bash
kunji --install-completion
```

## Install it

Run this in the shell you want completion for:

```bash
kunji --install-completion
```

kunji looks at which shell you are running and installs the matching script. There is no
argument to choose a shell: open that shell, then run the command in it. Real output from bash:

```text
bash completion installed in /home/you/.bash_completions/kunji.sh
Completion will take effect once you restart the terminal
```

The same command in zsh, fish and PowerShell prints the same two lines, with a different path
(see the table below).

Then [reload your shell](#reload-your-shell).

### What gets changed

| Shell | File kunji writes | Change to your own config |
| --- | --- | --- |
| bash | `~/.bash_completions/kunji.sh` | Adds `source '~/.bash_completions/kunji.sh'` (with your full home path) to `~/.bashrc` |
| zsh | `~/.zfunc/_kunji` | Adds `fpath+=~/.zfunc; autoload -Uz compinit; compinit` to `~/.zshrc`, and `zstyle ':completion:*' menu select` if your `~/.zshrc` has no `zstyle` line yet |
| fish | `~/.config/fish/completions/kunji.fish` | None. Fish loads that folder by itself |
| PowerShell | Your PowerShell profile (the path in `$PROFILE`) | Appends the completion script to the end of that file |

Running `--install-completion` twice is safe for bash, zsh and fish. For PowerShell it appends
the script again each time, so run it once.

## Show the script instead

To read the script, or to put it somewhere yourself, print it:

```bash
kunji --show-completion
```

This prints the script for the shell you run it in and changes no files. Output from fish:

```text
complete --command kunji --no-files --arguments "(env _KUNJI_COMPLETE=complete_fish _TYPER_COMPLETE_FISH_ACTION=get-args _TYPER_COMPLETE_ARGS=(commandline -cp) kunji)" --condition "env _KUNJI_COMPLETE=complete_fish _TYPER_COMPLETE_FISH_ACTION=is-args _TYPER_COMPLETE_ARGS=(commandline -cp) kunji"
```

From zsh:

```text
#compdef kunji

_kunji_completion() {
  eval $(env _TYPER_COMPLETE_ARGS="${words[1,$CURRENT]}" _KUNJI_COMPLETE=complete_zsh kunji)
}

compdef _kunji_completion kunji
```

From bash:

```bash
_kunji_completion() {
    local IFS=$'
'
    COMPREPLY=( $( env COMP_WORDS="${COMP_WORDS[*]}" \
                   COMP_CWORD=$COMP_CWORD \
                   _KUNJI_COMPLETE=complete_bash $1 ) )
    return 0
}

complete -o default -F _kunji_completion kunji
```

From PowerShell:

```powershell
Import-Module PSReadLine
Set-PSReadLineKeyHandler -Chord Tab -Function MenuComplete
$scriptblock = {
    param($wordToComplete, $commandAst, $cursorPosition)
    $Env:_KUNJI_COMPLETE = "complete_powershell"
    $Env:_TYPER_COMPLETE_ARGS = $commandAst.ToString()
    $Env:_TYPER_COMPLETE_WORD_TO_COMPLETE = $wordToComplete
    kunji | ForEach-Object {
        $commandArray = $_ -Split ":::"
        $command = $commandArray[0]
        $helpString = $commandArray[1]
        [System.Management.Automation.CompletionResult]::new(
            $command, $command, 'ParameterValue', $helpString)
    }
    $Env:_KUNJI_COMPLETE = ""
    $Env:_TYPER_COMPLETE_ARGS = ""
    $Env:_TYPER_COMPLETE_WORD_TO_COMPLETE = ""
}
Register-ArgumentCompleter -Native -CommandName kunji -ScriptBlock $scriptblock
```

If you save a script yourself, load it from your shell's startup file instead of running
`--install-completion`.

## Reload your shell

Open a new terminal window, or load the changed file in the current one:

| Shell | Command |
| --- | --- |
| bash | `source ~/.bashrc` |
| zsh | `source ~/.zshrc` |
| fish | Open a new terminal. Fish picks up the new file on its own, usually without a restart |
| PowerShell | `. $PROFILE` |

Then try it: type `kunji ` and press <kbd>Tab</kbd> to list the commands, or type `kunji --`
and press <kbd>Tab</kbd> to list the options.

## Remove it

kunji has no command to uninstall completion. Undo what the install did:

**bash**

```bash
rm ~/.bash_completions/kunji.sh
```

Then delete the line `source '.../.bash_completions/kunji.sh'` from `~/.bashrc`.

**zsh**

```bash
rm ~/.zfunc/_kunji
```

The lines kunji added to `~/.zshrc` (`fpath+=~/.zfunc; autoload -Uz compinit; compinit` and
the `zstyle` line) turn on completion for zsh in general. Other tools may rely on them, so
remove them only if you added nothing else that uses them.

**fish**

```bash
rm ~/.config/fish/completions/kunji.fish
```

**PowerShell**

Open the file whose path `$PROFILE` shows and delete the block that starts with
`Import-Module PSReadLine` and ends with the `Register-ArgumentCompleter ... -CommandName kunji`
line. If you ran the install more than once, delete every copy. Leave `Import-Module PSReadLine`
and `Set-PSReadLineKeyHandler` in place if your own profile uses them.

Open a new terminal afterwards. Tab no longer completes `kunji`.

## Good to know

- Completion is set up for the name `kunji`. An alias or a copy with another name gets none.
- Each Tab press starts kunji once to ask for the matches.

## Tested with

These steps were run with kunji 0.1.4 and Typer 0.29.3 on Linux, with a throwaway home folder.

| Shell | Install | Completes `kunji his` to `history` |
| --- | --- | --- |
| bash 5.2 | Yes | Yes |
| zsh 5.9 | Yes | Registered (`_comps[kunji]` is set); not checked with a real Tab press |
| fish 4.9 | Yes | Yes |
| PowerShell 7.6 on Linux | Yes | Yes |

Not tested: Windows PowerShell 5.1, PowerShell on Windows and macOS, bash and zsh on macOS, and
kunji installed by the one-line installer, pipx or a standalone binary (the tests used a Python
virtual environment). If the install prints `Couldn't get PowerShell user profile`, use
`kunji --show-completion` and add the script to your profile yourself.
