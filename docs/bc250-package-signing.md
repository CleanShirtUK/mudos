# Signing the BC-250 package repository

The Mudos release key is dedicated to the two packages in
`[mudos-bc250]`. Keep its private key and a protected backup with the
release owner. The packages, database and public key may be transferred
back to the publishing machine after signing.

1. Build with `builds/bc250/pkgs/build-repo.sh`. On the signing machine put
   one reviewed `umr` and one reviewed `cyan-skillfish-governor-smu`
   package in an input directory.
2. Run `builds/bc250/pkgs/sign-repo.sh FINGERPRINT INPUT NEW_OUTPUT`. It
   signs both packages and the repository database. Check its output before
   publishing.
3. Publish the complete bundle as assets under the `bc250-repo-signed`
   release tag. Keep the existing repository available for older images.
4. Export the dedicated public key in ASCII armor to
   `builds/bc250/pkgs/mudos-bc250.asc`. Confirm its full primary fingerprint
   with the release owner and commit it in
   `builds/bc250/pkgs/mudos-bc250.fingerprint` alongside the public key.
5. Test a fresh BC-250 ISO and an upgrade from an installed BC-250 at the
   commit carrying those files. The shared configuration script checks the
   pin, adds local trust and sets `SigLevel = Required TrustedOnly` for
   `[mudos-bc250]`. The ISO build uses a separate pacman keyring. Offline
   recovery rebuilds the installed keyring for the image it restores.

Round 2 can use the current repository until the release key is ready. A
disposable key verified trust setup, signature checks, rejection of a
modified database and rejection of a mismatched pin. On the signed
repository, check a fresh install and an upgrade, and try a modified
package, a missing signature and a database signed with an unrelated key.
Keep an independent backup of the signing key and
publish a replacement public key through the trusted Mudos update path
before retiring the old key.
