# Mudos: interactive shell hint for the unprivileged console account.
case $- in
    *i*)
        if [ "$(id -un 2>/dev/null)" = "mudos" ]; then
            sudo() {
                printf 'mudos does not have sudo. Switch to admin first with: su - admin\n' >&2
                return 1
            }
        fi
        ;;
esac
