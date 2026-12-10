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

//! Consume buffers finished outside the loan's internal Rust builder.
use iceoryx2::prelude::*;

#[path = "../../examples/rust/flatbuffer_request_response/data_props_generated.rs"]
#[allow(clippy::all, unused_imports, dead_code)]
mod data_props_generated;
use data_props_generated::example::{DataProps, DataPropsArgs};

#[test]
fn already_finished_requests_and_responses_keep_the_same_storage_twice() {
    // Precondition: real native FlatBuffers ports, each with one mutable loan.
    let schema: FilePath = std::env::var("IOX2_FOREIGN_FLATBUFFER_SCHEMA")
        .expect("generate data_props.bfbs and set IOX2_FOREIGN_FLATBUFFER_SCHEMA")
        .as_str()
        .try_into()
        .unwrap();
    let node = NodeBuilder::new()
        .create::<ipc_threadsafe::Service>()
        .unwrap();
    let name: ServiceName = format!(
        "faber_foreign_{}_{}",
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
        .request_response::<Flatbuffer<DataProps>, Flatbuffer<DataProps>>()
        .request_flatbuffer_schema_path(&schema)
        .response_flatbuffer_schema_path(&schema)
        .request_payload_alignment(Alignment::new(8).unwrap())
        .response_payload_alignment(Alignment::new(8).unwrap())
        .max_response_buffer_size(1)
        .max_loaned_requests(1)
        .enable_safe_overflow_for_responses(false)
        .enable_fire_and_forget_requests(false)
        .create()
        .unwrap();
    let client = factory
        .client_builder()
        .initial_reserved_memory(128)
        .max_active_requests(1)
        .allocation_strategy(AllocationStrategy::Static)
        .create()
        .unwrap();
    let server = factory
        .server_builder()
        .initial_reserved_memory(128)
        .max_loaned_responses_per_request(1)
        .allocation_strategy(AllocationStrategy::Static)
        .create()
        .unwrap();
    let mut request_storage = Vec::new();
    let mut response_storage = Vec::new();
    let mut received = Vec::new();
    let mut replies = Vec::new();

    // Test: finish independent SDK-allocated builders, then consume their loans unchanged.
    for round in 0..2 {
        let request = client.loan_flatbuffer().unwrap();
        let mut foreign =
            flatbuffers::FlatBufferBuilder::new_in(request.__internal_create_resizable_memory());
        let root = DataProps::create(
            &mut foreign,
            &DataPropsArgs {
                received_entries_len: 7 + round,
            },
        );
        foreign.finish(root, None);
        let pointer = foreign.finished_data().as_ptr();
        drop(foreign);
        // SAFETY: a complete DataProps starts here in this loan's latest allocation;
        // the independent builder has retired and the internal builder was never used.
        let ready = unsafe { request.assume_init_from_serialized(pointer) };
        request_storage.push(ready.payload_bytes().as_ptr() == pointer);
        let pending = ready.send().unwrap();
        let active = server.receive().unwrap().unwrap();
        received.push(
            flatbuffers::root::<DataProps>(active.payload_bytes())
                .unwrap()
                .received_entries_len(),
        );
        let response = active.loan_flatbuffer().unwrap();
        let mut foreign =
            flatbuffers::FlatBufferBuilder::new_in(response.__internal_create_resizable_memory());
        let root = DataProps::create(
            &mut foreign,
            &DataPropsArgs {
                received_entries_len: 17 + round,
            },
        );
        foreign.finish(root, None);
        let pointer = foreign.finished_data().as_ptr();
        drop(foreign);
        // SAFETY: the completed response belongs to this loan, with no live mutable view.
        let ready = unsafe { response.assume_init_from_serialized(pointer) };
        response_storage.push(ready.payload_bytes().as_ptr() == pointer);
        ready.send().unwrap();
        let response = pending.receive().unwrap().unwrap();
        replies.push(
            flatbuffers::root::<DataProps>(response.payload_bytes())
                .unwrap()
                .received_entries_len(),
        );
        drop(response);
        drop(active);
        drop(pending);
    }

    // Postcondition: finalization added no second root or payload allocation, and both ports reused capacity.
    assert_eq!(request_storage, vec![true; 2]);
    assert_eq!(response_storage, vec![true; 2]);
    assert_eq!(received, vec![7, 8]);
    assert_eq!(replies, vec![17, 18]);
}
