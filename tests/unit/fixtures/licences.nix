{
  inputs.nixpkgs = { url = "path:./before"; flake = false; };
  outputs = { nixpkgs, ... }: {
    lib.licencesOf = names: builtins.listToAttrs (map (name: { inherit name; value = [ (builtins.readFile "${nixpkgs}/${name}") ]; }) names);
  };
}
