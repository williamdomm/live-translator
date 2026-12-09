"""Entry point of the packaged app (PyInstaller). Without arguments it opens the terminal UI."""

import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()  # child processes of a frozen app re-run this executable

    from livetrans.cli.app import main

    main()
