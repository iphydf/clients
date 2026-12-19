# Tools for ./test, from the nixpkgs our Android apps use.
{ c-toxcore }:
let
  inherit (import (c-toxcore + "/other/android") { }) pkgs;
in
{
  # An x86_64 emulator, which runs arm64 apps through its ARM translation.
  android = (pkgs.androidenv.composeAndroidPackages {
    platformVersions = [ "35" ];
    buildToolsVersions = [ "35.0.0" ];
    includeEmulator = true;
    includeSystemImages = true;
    systemImageTypes = [ "google_apis" ];
    abiVersions = [ "x86_64" ];
  }).androidsdk;

  linux = pkgs.buildEnv {
    name = "clients-test-linux";
    paths = with pkgs; [ xvfb imagemagick ];
  };
}
