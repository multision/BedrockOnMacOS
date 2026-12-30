"""The steps of a launch the Blood backend (blood/launch.blood) asks Python for: the ones that move or copy the player's
worlds and packs, and unpacking Microsoft's GameInput installer. Each is what scripts/launch-experiment.py does itself.

    launcher_launch_step.py share-content PREFIX
    launcher_launch_step.py recover-content PREFIX ROAMING
    launcher_launch_step.py global-skins PREFIX EDITION
    launcher_launch_step.py gameinput PREFIX INSTALLER [repair]
"""
import os
import sys

from launcher_requirements import runtime_os_error


def main(step, prefix, *rest):
    if step == 'share-content':
        import launcher_shared_content
        launcher_shared_content.prepare(prefix)
    elif step == 'recover-content':
        import launcher_content_migration
        launcher_content_migration.prepare(None, prefix, dict(os.environ), roaming=rest[0])
    elif step == 'global-skins':
        import launcher_global_skins
        launcher_global_skins.restore(prefix, rest[0], emit=lambda message: print(message, flush=True))
    elif step == 'gameinput':
        from prefix_setup import place_gameinput
        place_gameinput(prefix, rest[0], repair='repair' in rest[1:])
    else:
        raise SystemExit('Unknown launch step: ' + step)


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except RuntimeError as error:
        raise SystemExit(str(error))
    except OSError as error:
        raise SystemExit(runtime_os_error(error))
