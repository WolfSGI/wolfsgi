from functools import cached_property


class immutable_cached_property(cached_property):

    def __set__(self, instance, value):
        raise AttributeError("can't set attribute")

    def __delete__(self, instance):
        """Read it again next time, if what it comes from has changed."""
        instance.__dict__.pop(self.attrname, None)
