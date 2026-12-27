"""A pretend phone in the terminal: you play the patient by typing.

It has the same five methods the Asterisk phone will have (see call_runner.py),
so the connector runs exactly the same way it will on a real call.
"""
from call_runner import PatientHungUp

DIAL_RESULTS = {"a": "answered", "v": "voicemail", "n": "no_answer", "b": "busy"}


class ConsolePhone:
    def dial(self, number):
        print("\n[phone] Dialing the test number...")
        choice = input("What happens? a = answered, v = voicemail, n = no answer, b = busy: ")
        return DIAL_RESULTS.get(choice.strip().lower()[:1], "answered")

    def say(self, text, language):
        if text:
            print("\n[%s voice] %s" % (language, text))

    def listen(self, language, settings):
        heard = input("[you say] (Enter = silence, 'hangup' = hang up): ")
        if heard.strip().lower() == "hangup":
            raise PatientHungUp()
        return heard

    def hangup(self):
        print("[phone] The call ends.")

    def transfer(self, extension, note):
        print("[phone] Transferred to extension %s." % extension)
        if note:
            print("[phone] Note for the staff member: %s" % note)
        return "answered"
