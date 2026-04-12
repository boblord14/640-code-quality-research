def run_full_pipeline_processing():
    """
    Main pipeline. What am I doing here?

    Mostly summing the 5 composite sum pillars and then doing some weighting magic to get a final score out.

    For weights, I have this fancy chart from a paper with percentages of our pillars here.
    The best way to go about it is compute values for our sub categories, sum them
    into the final pillars, then weight them based on the initial %s there. Make all %s add to 1, then just multiply the
     scores for each pillars by that to get an actual score.

     Weights from fig 3 in the paper are something like
     Readability- 82%
     Structure- 65%
     Documentation- 38%
     Correctness/Testability- 32% and 29% respectively, averaged to 30.5%
     Maintainability- 27%

     These sum to 242.5% which give us

     Readability- 0.338
     Structure- 0.268
     Documentation- 0.156
     Correctness/Testability- 0.126
     Maintainability- 0.111
    :return: Final score for the repository. Normalized from 0 to 1.
    """

    readability_score = readability_pipeline()
    structure_score = structure_pipeline()
    documentation_score = documentation_pipeline()
    correctness_test_score = correctness_testability_pipeline()
    maintainability_score = maintainability_pipeline()

    readability_score *= 0.338
    structure_score *= 0.268
    documentation_score *= 0.156
    correctness_test_score *= 0.126
    maintainability_score *= 0.111

    final_score = readability_score + structure_score + documentation_score + correctness_test_score + maintainability_score

    return final_score


def readability_pipeline():
    name_score = name_length_check()
    case_mix_score = case_mixing_check()
    poor_name_score = poor_naming_check()
    commented_code_score = commented_out_code_check()


def name_length_check():
    pass


def case_mixing_check():
    pass


def poor_naming_check():
    pass


def commented_out_code_check():
    pass


def correctness_testability_pipeline():
    test_score = test_file_check()
    ci_score = ci_presence_check()
    pass_score = ci_passing_check()


def test_file_check():
    pass


def ci_presence_check():
    pass


def ci_passing_check():
    pass


def maintainability_pipeline():
    file_score = file_modification_check()
    commit_name_score = commit_naming_check()
    refactor_score = refactor_rate_check()


def file_modification_check():
    pass


def commit_naming_check():
    pass


def refactor_rate_check():
    pass


def structure_pipeline():
    file_score = file_length_check()
    function_score = function_length_check()
    ratio_score = ratio_check()


def file_length_check():
    pass


def function_length_check():
    pass


def ratio_check():
    pass


def documentation_pipeline():
    docstring_score = docstring_check()
    comment_score = comment_length_check()
    token_score = token_ratio_check()


def docstring_check():
    pass


def comment_length_check():
    pass


def token_ratio_check():
    pass
