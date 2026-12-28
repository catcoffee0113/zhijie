import unittest
from multimind.production.narrative import BookPlan, VolumePlan
from multimind.production.volume_outline import combine_volume_plan, segment_ranges

class VolumeOutlineTests(unittest.TestCase):
    def test_respects_author_boundaries_and_short_tail(self):
        plan=BookPlan('x',(), 'end', tuple(VolumePlan(str(i),'v','p',s,e,'c') for i,(s,e) in enumerate(((61,75),(76,90),(91,105),(106,120)))) )
        v=combine_volume_plan(plan)
        self.assertEqual((v.start_chapter,v.end_chapter),(61,75))
        self.assertEqual(segment_ranges(v),[(61,66),(67,72),(73,75)])
        v2=combine_volume_plan(plan, active_chapter=76)
        self.assertEqual((v2.start_chapter,v2.end_chapter),(76,90))
        self.assertEqual(segment_ranges(v2),[(76,81),(82,87),(88,90)])

if __name__=='__main__': unittest.main()
