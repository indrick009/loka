"""Rate every active dating profile (see ``domain.rating``) and print it.

    python -m loka.interfaces.cli.dating_ratings          # rate and show
    python -m loka.interfaces.cli.dating_ratings --again  # place every photo anew

Run by cron every three hours: the model's starting point is kept with the
photo it was given for, so only a new photo is sent; the ratings follow the
answers received. A woman's next proposal after a « non » is rated at least
as high (``domain.rating.ladder``; owner, 29 Dec 2026).
"""

from __future__ import annotations

import argparse
import asyncio

from loka.bounded_contexts.dating.domain.rating import anchors, rating
from loka.bounded_contexts.dating.infrastructure.face_scale import FaceScale
from loka.bounded_contexts.dating.infrastructure.store import SqlAlchemyDatingStore
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import get_settings
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.object_storage.media import S3MediaStorage


async def main(again: bool) -> None:
    settings = get_settings()
    database = Database(settings.database, application_name="dating-ratings")
    await database.connect()
    scale = FaceScale(settings.ai, S3MediaStorage(settings.object_storage))
    try:
        async with unit_of_work(database) as uow:
            store = SqlAlchemyDatingStore(uow.session)
            members = [m for m in await store.members() if m.sex in ("HOMME", "FEMME")]
            refusals = await store.refusals()
            kept = {} if again else await store.rating_starts()
        answers = {pid: (total - no, total) for pid, (no, total) in refusals.items()}
        by_id = {m.profile_id: m for m in members}
        for sex in ("HOMME", "FEMME"):
            group = [m for m in members if m.sex == sex]
            ends = anchors([m.profile_id for m in group], answers)
            if ends is None:
                print(f"{sex}: pas assez de réponses pour fixer le haut et le bas")
                continue
            top, bottom = by_id[ends.top], by_id[ends.bottom]
            print(f"\n== {sex} : haut = {top.first_name}, bas = {bottom.first_name}")
            rows = []
            for member in group:
                old_start, old_photo = kept.get(member.profile_id, (None, ""))
                if member.profile_id == ends.top:
                    start: float | None = 5.0
                elif member.profile_id == ends.bottom:
                    start = 1.0
                elif old_photo == member.photo_key and old_start is not None:
                    start = old_start
                else:
                    start = await scale.place(
                        sex, top.photo_key, bottom.photo_key, member.photo_key
                    )
                yes, seen = answers.get(member.profile_id, (0, 0))
                value = rating(start, yes, seen)
                async with unit_of_work(database) as uow:
                    await SqlAlchemyDatingStore(uow.session).update_rating(
                        member.profile_id, value, start, member.photo_key
                    )
                    await uow.commit()
                rows.append((value, member.first_name, start, yes, seen))
            for value, name, start, yes, seen in sorted(rows, reverse=True):
                ia = "  -" if start is None else f"{start:3.1f}"
                print(f"{value:4.2f}  {name[:22]:22}  IA {ia}  oui {yes}/{seen}")
    finally:
        await database.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--again", action="store_true")
    asyncio.run(main(parser.parse_args().again))
