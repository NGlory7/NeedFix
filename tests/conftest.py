from hypothesis import settings

# How long an example takes depends on how busy the computer is.
settings.register_profile("needfix", deadline=None)
settings.load_profile("needfix")
