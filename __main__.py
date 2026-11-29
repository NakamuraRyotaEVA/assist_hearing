from tkinter import Tk

from assist_hearing.app import App, set_app_id

set_app_id()
root = Tk()
App(root)
root.mainloop()
