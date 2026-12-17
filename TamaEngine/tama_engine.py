"""
TAMA ENGINE - offline chess trainer.

    Double-click  "Start Tama Engine.bat"   (or run:  python tama_engine.py)

Tab 1 "Practice vs bot":  play Stockfish, the built-in human-like bot, Maia (Lc0) or Maia-3,
                          with hints you can hover, move labels and live accuracy.
Tab 2 "Game Review":      Game Review with a coach: Report / Analysis / Insights.
Tab 3 "Train":            daily plan, puzzles, Woodpecker, Blunder Fix, opening trainer, Chess DNA.

Keep all tama_*.py files together in the same folder.
"""
import sys

from PySide6.QtWidgets import QApplication, QMainWindow, QStackedWidget

import tama_coach
import tama_practice
import tama_review
import tama_train
from tama_practice import APP_NAME, NavBar, apply_theme

PLAY, REVIEW, TRAIN = 0, 1, 2


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(900, 620)
        self.resize(1180, 820)
        self.navs = []
        self.stack = QStackedWidget()
        self.practice = tama_practice.Main()
        self.practice.nav_slot.addWidget(self.make_nav(0))
        self.review = tama_review.ReviewTab()
        self.review.nav_slot.addWidget(self.make_nav(REVIEW))
        self.train = tama_train.TrainTab()
        self.train.nav_slot.addWidget(self.make_nav(TRAIN))
        self.practice.review_btn.clicked.connect(self.review_practice_game)
        self.review.open_train.connect(self.open_train)
        self.train.go_tab.connect(lambda i: self.switch(REVIEW if i == 2 else PLAY))
        self.stack.addWidget(self.practice)
        self.stack.addWidget(self.review)
        self.stack.addWidget(self.train)
        self.setCentralWidget(self.stack)
        self.switch(0)

    def make_nav(self, current):
        nav = NavBar(current)
        nav.switched.connect(self.switch)
        self.navs.append(nav)
        return nav

    def switch(self, index):
        self.stack.setCurrentIndex(index)
        for nav in self.navs:
            nav.set_current(index)
        if index == TRAIN and self.train.mode in ("today", "dna"):
            self.train.show_mode(self.train.mode)        # fresh numbers after a review

    def open_train(self, mode):
        self.switch(TRAIN)
        if mode == "puzzles":
            tama_coach.store().data["pz_filter"] = 1          # "From my games"
        self.train.show_mode(mode)

    def review_practice_game(self):
        if not self.practice.board.move_stack:
            return
        self.switch(REVIEW)
        self.review.load_pgn(self.practice.game_pgn())

    def closeEvent(self, e):
        self.train.shutdown()
        self.review.shutdown()
        self.practice.shutdown()
        super().closeEvent(e)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    apply_theme(app)
    if not tama_practice.resolve_stockfish():
        sys.exit("No Stockfish selected.")
    win = App()
    win.show()
    sys.exit(app.exec())
