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
3. Stage the complete bundle at a separate release URL and test a fresh ISO
   and an upgrade from an installed console. Pin the full public-key
   fingerprint in the reviewed Mudos source before switching either client.
4. Import the pinned public key into the installer and installed pacman
   keyrings. Verify it matches the committed fingerprint before locally
   signing it as trusted. Change the Mudos repository to
   `SigLevel = Required TrustedOnly` only once the signed URL and key are
   available together. The other BC-250 repositories have their own owners
   and policies.

Round 2 can use the current repository until the release key is ready. Test
rejection of a modified package, a missing signature and a database signed
by an unrelated key. Keep an independent backup of the signing key and
publish a replacement public key through the trusted Mudos update path
before retiring the old key.
