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

from sqlalchemy import TIMESTAMP
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy import Column, String, Integer, Sequence

Base = declarative_base()


class Tokens(Base):
    """
    Represents Tokens Database Table
    """
    __tablename__ = 'Tokens'
    token_id = Column(Integer, Sequence('token_id', start=1, increment=1), autoincrement=True, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    user_email = Column(String, nullable=False, index=True)
    project_id = Column(String, nullable=False, index=True)
    comment = Column(String, nullable=False)
    state = Column(Integer, nullable=False, index=True)
    token_hash = Column(String, nullable=False, index=True)
    # sha256 hex of the compact JWS handed out as id_token. This is what the
    # services that enforce revocation compute from the bearer token, so it is
    # what the revoke list publishes. token_hash stays CM's own lookup key.
    # NULL for rows created before the column existed.
    token_sha256 = Column(String, nullable=True, index=True)
    # "agent" for a token minted by /tokens/create_agent; NULL for a user's own token.
    actor = Column(String, nullable=True)
    # token_hash of the user's token an agent token was derived from. Revoking
    # the parent revokes its agent tokens. NULL for a user's own token.
    parent_token_hash = Column(String, nullable=True, index=True)
    created_from = Column(String, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), nullable=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)


class LlmKeys(Base):
    """
    Represents LLM API Keys Database Table
    """
    __tablename__ = 'LlmKeys'
    id = Column(Integer, Sequence('llm_key_id_seq', start=1, increment=1), autoincrement=True, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    user_email = Column(String, nullable=False, index=True)
    llm_key_id = Column(String, nullable=False, unique=True, index=True)
    llm_key_name = Column(String, nullable=True)
    api_key_hash = Column(String, nullable=False, index=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    comment = Column(String, nullable=True)
