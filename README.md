## New Tests:
#### 1.) Multi file commit-
This test creates a repo that has both a file edit and a file creation in the same commit, with different files for each one. 
This creates a commit that should have 2 rows of file changes, and the test verifies that commit 2(in this case) actually has 
two rows of file data. 

#### 2.) File rename commit-
This test creates a repo that has a file that gets renamed, and ensures that git actually picks it up with a `change_type`
of `R`. This is the rename type, and all we need to do is check that the file table has a row with an `R` in it.