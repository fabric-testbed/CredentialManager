#!/usr/bin/env python3
# MIT License
#
# Copyright (c) 2020 FABRIC Testbed
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
#
#
# Author: Komal Thareja (kthare10@renci.org)
from datetime import datetime
from typing import List

from fabric_cm.db import Base, Tokens, LlmKeys
from sqlalchemy import create_engine, desc, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import scoped_session, sessionmaker


# Columns added after the first release. create_all only creates missing
# tables, never missing columns, so each one is added here. Every statement must
# be safe to run on every start.
SCHEMA_MIGRATIONS = (
    'ALTER TABLE "Tokens" ADD COLUMN IF NOT EXISTS token_sha256 VARCHAR',
    # Same name create_all gives the index on a fresh database.
    'CREATE INDEX IF NOT EXISTS "ix_Tokens_token_sha256" ON "Tokens" (token_sha256)',
    'ALTER TABLE "Tokens" ADD COLUMN IF NOT EXISTS actor VARCHAR',
    'ALTER TABLE "Tokens" ADD COLUMN IF NOT EXISTS parent_token_hash VARCHAR',
    'CREATE INDEX IF NOT EXISTS "ix_Tokens_parent_token_hash" ON "Tokens" (parent_token_hash)',
)

# Arbitrary, fixed key for pg_advisory_xact_lock, so that processes starting
# together create and migrate the schema one at a time.
SCHEMA_LOCK_KEY = 0x434D5343  # "CMSC"


class DbApi:
    """
    Implements interface to Postgres database
    """

    def __init__(self, *, user: str, password: str, database: str, db_host: str, logger):
        # Connecting to PostgreSQL server using psycopg2 DBAPI
        # Use URL.create() to safely handle special characters in credentials
        db_host_name = db_host.split(":")[0] if ":" in db_host else db_host
        db_port = int(db_host.split(":")[1]) if ":" in db_host else 5432
        db_url = URL.create(
            drivername="postgresql+psycopg2",
            username=user,
            password=password,
            host=db_host_name,
            port=db_port,
            database=database,
        )
        self.db_engine = create_engine(
            db_url,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
            pool_recycle=3600,
        )
        self.logger = logger
        self.Session = scoped_session(sessionmaker(bind=self.db_engine))

    def get_session(self):
        return self.Session()

    def remove_session(self):
        self.Session.remove()

    def create_db(self):
        """
        Create the tables, then add any columns newer than the existing tables.

        Runs in one transaction under an advisory lock: concurrent CREATE TABLE
        or CREATE INDEX IF NOT EXISTS can otherwise fail on a duplicate name.
        """
        with self.db_engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SCHEMA_LOCK_KEY})
            Base.metadata.create_all(conn)
            for statement in SCHEMA_MIGRATIONS:
                conn.execute(text(statement))

    def set_logger(self, logger):
        """
        Set the logger
        """
        self.logger = logger

    def reset_db(self):
        """
        Reset the database
        """
        session = self.get_session()
        try:
            session.query(Tokens).delete()
            session.commit()
        except Exception as e:
            session.rollback()
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()

    def add_token(self, *, user_id: str, user_email: str, project_id: str, created_from: str, state: int,
                  token_hash: str, created_at: datetime, expires_at: datetime, comment: str,
                  token_sha256: str = None, actor: str = None, parent_token_hash: str = None):
        """
        Add a token
        @param user_id User ID
        @param user_email User Email
        @param project_id Project ID
        @param created_from Remote IP Address
        @param state Token State
        @param token_hash Token hash
        @param created_at creation time of the token
        @param expires_at expiration time of the token
        @param comment comment describing when token was created
        @param token_sha256 sha256 hex of the token as issued; published in the revoke list
        @param actor "agent" for an agent token; None for a user's own token
        @param parent_token_hash token_hash of the token an agent token was derived from
        """
        session = self.get_session()
        try:
            # Save the token in the database
            token_obj = Tokens(user_id=user_id, user_email=user_email, project_id=project_id,
                               created_from=created_from, state=state, token_hash=token_hash,
                               token_sha256=token_sha256, actor=actor,
                               parent_token_hash=parent_token_hash,
                               expires_at=expires_at, created_at=created_at, comment=comment)
            session.add(token_obj)
            session.commit()
        except Exception as e:
            session.rollback()
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()

    def update_token(self, *, token_hash: str, state: int):
        """
        Update token
        @param token_hash token_hash
        @param state Token State
        """
        session = self.get_session()
        try:
            token = session.query(Tokens).filter_by(token_hash=token_hash).one_or_none()
            if token is not None:
                token.state = state
            else:
                raise Exception(f"Token #{token_hash} not found!")
            session.commit()
        except Exception as e:
            session.rollback()
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()

    def remove_token(self, *, token_hash: str):
        """
        Remove a token
        @param token_hash token hash
        """
        session = self.get_session()
        try:
            # Delete the actor in the database
            session.query(Tokens).filter_by(token_hash=token_hash).delete()
            session.commit()
        except Exception as e:
            session.rollback()
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()

    def get_tokens(self, *, user_id: str = None, user_email: str = None, project_id: str = None,
                   token_hash: str = None, expires: datetime = None, states: List[int] = None,
                   offset: int = 0, limit: int = 5, token_sha256: str = None,
                   parent_token_hash: str = None) -> list:
        """
        Get tokens
        @param user_id      User Id
        @param user_email   User's email
        @param project_id   Project Id
        @param token_hash   Token hash
        @param token_sha256 sha256 hex of the token as issued
        @param parent_token_hash token_hash of the parent, to find its agent tokens
        @param expires      Expiration Time
        @param states       list of states
        @param offset       offset
        @param limit        limit
        @return list of tokens
        """
        result = []
        session = self.get_session()
        try:
            filter_dict = self.__create_token_filter(user_id=user_id, project_id=project_id, user_email=user_email,
                                                     token_hash=token_hash, token_sha256=token_sha256,
                                                     parent_token_hash=parent_token_hash)

            rows = session.query(Tokens).filter_by(**filter_dict)

            if expires is not None:
                rows = rows.filter(Tokens.expires_at < expires)

            if states is not None:
                rows = rows.filter(Tokens.state.in_(states))

            rows = rows.order_by(desc(Tokens.expires_at))

            if offset is not None and limit is not None:
                rows = rows.offset(offset).limit(limit)

            for row in rows.all():
                result.append(self.__generate_dict_from_row(row=row))
        except Exception as e:
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()
        return result

    @staticmethod
    def __create_token_filter(*, user_id: str, user_email: str, project_id: str, token_hash: str,
                              token_sha256: str = None, parent_token_hash: str = None) -> dict:

        filter_dict = {}
        if user_id is not None:
            filter_dict['user_id'] = user_id
        if user_email is not None:
            filter_dict['user_email'] = str(user_email)
        if project_id is not None:
            filter_dict['project_id'] = str(project_id)
        if token_hash is not None:
            filter_dict['token_hash'] = token_hash
        if token_sha256 is not None:
            filter_dict['token_sha256'] = token_sha256
        if parent_token_hash is not None:
            filter_dict['parent_token_hash'] = parent_token_hash
        return filter_dict

    @staticmethod
    def __generate_dict_from_row(row):
        d = row.__dict__.copy()
        for k in row.__dict__:
            if d[k] is None:
                d.pop(k)
        return d

    def add_llm_key(self, *, user_id: str, user_email: str, llm_key_id: str,
                    llm_key_name: str, api_key_hash: str,
                    created_at: datetime, expires_at: datetime = None, comment: str = None):
        """
        Add an LLM key record
        @param user_id User ID (FABRIC UUID)
        @param user_email User Email
        @param llm_key_id Key identifier from LLM proxy
        @param llm_key_name Human-readable key alias
        @param api_key_hash SHA256 hash of the API key
        @param created_at Creation time
        @param expires_at Expiration time
        @param comment Comment
        """
        session = self.get_session()
        try:
            key_obj = LlmKeys(user_id=user_id, user_email=user_email, llm_key_id=llm_key_id,
                               llm_key_name=llm_key_name, api_key_hash=api_key_hash,
                               created_at=created_at, expires_at=expires_at, comment=comment)
            session.add(key_obj)
            session.commit()
        except Exception as e:
            session.rollback()
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()

    def get_llm_keys(self, *, user_email: str = None, llm_key_id: str = None,
                     offset: int = 0, limit: int = 200) -> list:
        """
        Get LLM keys
        @param user_email User's email
        @param llm_key_id LLM key identifier
        @param offset offset
        @param limit limit
        @return list of LLM key records
        """
        result = []
        session = self.get_session()
        try:
            filter_dict = {}
            if user_email is not None:
                filter_dict['user_email'] = user_email
            if llm_key_id is not None:
                filter_dict['llm_key_id'] = llm_key_id

            rows = session.query(LlmKeys).filter_by(**filter_dict)
            rows = rows.order_by(desc(LlmKeys.created_at))

            if offset is not None and limit is not None:
                rows = rows.offset(offset).limit(limit)

            for row in rows.all():
                result.append(self.__generate_dict_from_row(row=row))
        except Exception as e:
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()
        return result

    def remove_llm_key(self, *, llm_key_id: str):
        """
        Remove an LLM key record
        @param llm_key_id LLM key identifier
        """
        session = self.get_session()
        try:
            session.query(LlmKeys).filter_by(llm_key_id=llm_key_id).delete()
            session.commit()
        except Exception as e:
            session.rollback()
            self.logger.error(f"Exception occurred: {e}", stack_info=True)
            raise e
        finally:
            self.remove_session()
