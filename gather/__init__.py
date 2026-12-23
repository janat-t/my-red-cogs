from .gather import Gather


async def setup(bot):
    await bot.add_cog(Gather(bot))
