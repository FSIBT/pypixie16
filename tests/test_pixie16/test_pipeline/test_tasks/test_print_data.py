import time

import pixie16


class Test_PrintData:
    @staticmethod
    def test_print_data():
        pipe = pixie16.pipeline.Pipeline()
        pipe.connect(["PrintData"])
        pipe.start()
        pipe.poll()
        pipe.quit()
