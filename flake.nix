{
  description = "beets-flask development environment";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs =
    { nixpkgs, ... }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];

      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            go-task
            uv
            python312
            nodejs_22
            pnpm_12
            redis
            ffmpeg
            imagemagick
            tmux
          ];

          # Prefer the Nix-provided Python over uv-managed downloads.
          UV_PYTHON_PREFERENCE = "only-system";

          # Enable shell completions for task.
          shellHook = ''
            case $- in
              *i*)
                if [ -n "''${BASH_VERSION:-}" ]; then
                  if ! declare -F _init_completion >/dev/null; then
                    source ${pkgs.bash-completion}/share/bash-completion/bash_completion
                  fi
                  source ${pkgs.go-task}/share/bash-completion/completions/task.bash
                elif [ -n "''${ZSH_VERSION:-}" ]; then
                  fpath=(${pkgs.go-task}/share/zsh/site-functions $fpath)
                  autoload -Uz compinit && compinit -u
                fi
                ;;
            esac
          '';
        };
      });
    };
}
