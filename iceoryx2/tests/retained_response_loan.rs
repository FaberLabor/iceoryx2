// Copyright (c) 2026 Contributors to the Eclipse Foundation
//
// See the NOTICE file(s) distributed with this work for additional
// information regarding copyright ownership.
//
// This program and the accompanying materials are made available under the
// terms of the Apache Software License 2.0 which is available at
// https://www.apache.org/licenses/LICENSE-2.0, or the MIT license
// which is available at https://opensource.org/licenses/MIT.
//
// SPDX-License-Identifier: Apache-2.0 OR MIT

use iceoryx2::{
    port::{BackpressureAction, LoanError, SendError},
    prelude::*,
};

#[test]
fn refused_responses_retain_storage_and_release_the_port_lock_twice() {
    // Precondition: one response queue slot and one mutable response loan.
    let node = NodeBuilder::new()
        .create::<ipc_threadsafe::Service>()
        .unwrap();
    let name: ServiceName = format!(
        "faber_retained_{}_{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    )
    .as_str()
    .try_into()
    .unwrap();
    let factory = node
        .service_builder(&name)
        .request_response::<u64, u64>()
        .max_response_buffer_size(1)
        .enable_safe_overflow_for_responses(false)
        .enable_fire_and_forget_requests(false)
        .create()
        .unwrap();
    let server = factory
        .server_builder()
        .max_loaned_responses_per_request(1)
        .backpressure_strategy(BackpressureStrategy::DiscardData)
        .set_backpressure_handler(|_| BackpressureAction::DiscardDataAndFail)
        .create()
        .unwrap();
    let first = factory.client_builder().create().unwrap();
    let second = factory.client_builder().create().unwrap();
    let pending = first.send_copy(7).unwrap();
    let active = server.receive().unwrap().unwrap();
    let mut failures = Vec::new();
    let mut same_storage = Vec::new();
    let mut limits = Vec::new();
    let mut requests = Vec::new();
    let mut replies = Vec::new();

    // Test: refuse a full queue, process another client and retry the same loan.
    for round in 0..2 {
        let mut queued = active.loan().unwrap();
        *queued.payload_mut() = 42 + round;
        queued.send().unwrap();
        let mut response = active.loan().unwrap();
        *response.payload_mut() = 52 + round;
        let before = response.payload() as *const u64;
        let failure = response.send_with_returned_loan().unwrap_err();
        failures.push(failure.error);
        same_storage.push(std::ptr::eq(before, failure.response.payload()));
        limits.push(active.loan().unwrap_err());
        let other = second.send_copy(9 + round).unwrap();
        requests.push(*server.receive().unwrap().unwrap().payload());
        drop(other);
        let first_reply = pending.receive().unwrap().unwrap();
        replies.push(*first_reply.payload());
        drop(first_reply);
        failure.response.send_with_returned_loan().unwrap();
        let second_reply = pending.receive().unwrap().unwrap();
        replies.push(*second_reply.payload());
        drop(second_reply);
    }

    // Postcondition: no allocation was replaced, ingress progressed and limits recovered.
    assert_eq!(failures, vec![SendError::UnableToDeliver; 2]);
    assert_eq!(same_storage, vec![true; 2]);
    assert_eq!(limits, vec![LoanError::ExceedsMaxLoans; 2]);
    assert_eq!(requests, vec![9, 10]);
    assert_eq!(replies, vec![42, 52, 43, 53]);
}
